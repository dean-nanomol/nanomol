/*
arduino_multiplexer_12_12_1

Relay multiplexer with 3 channels and 25 pins. Each channel is a common line, which relays connect to its pins:
  channel 1: pins 1 to 6 and 14 to 19    (12 pins)
  channel 2: pins 8 to 13 and 20 to 25   (12 pins)
  channel 3: pin 7                       (1 pin)
Channel N is the common line labelled COM_MEAS_N on the PCB. The name lists how many pins each channel reaches, in
channel order.

Pins are the multiplexer's pins, numbered 1 to 25 as on its PCB, not Arduino pins. Each pin has one relay, switched by
one output of two MCP23017 I/O expanders on I2C. Switching a pin on connects it to its channel. Any number of pins
can be on at the same time, even several of one channel: the Python driver and window can limit that to one per
channel. Every command that switches relays replies only once their contacts have settled, so that a measurement
started after the reply never sees a contact that is still moving or bouncing.

Built from serial_communication_template, which describes the serial protocol in full: 115200 baud, the computer
ends every line with '\n', and every line gets exactly one reply line, OK for a command, the value for a query, or
"ERROR: <message>". The Python driver is nanomol/instruments/arduino_multiplexer_12_12_1.py.

Commands and queries
*IDN?
  reply: eMolMat, arduino_multiplexer_12_12_1, <serial number>, <firmware version>
    serial number : as written by set_board_serial.ino, or unset, invalid or none (see the template)
*RST
  puts the instrument in its initial state, the same as after power-up: expanders reset, every pin off
  reply: OK, once the relays have settled
on N
  N : int, pin number, 1 to 25
  switches pin N on, connecting it to its channel
  reply: OK, once the relay has settled
off N
  N : int, pin number, 1 to 25
  switches pin N off
  reply: OK, once the relay has settled
off all
  switches every pin off
  reply: OK, once the relays have settled
status?
  reply: 25 digits, the state of pins 1 to 25 in order, 1 (on) or 0 (off), read back from the expanders.
    For example 0000000100000000000000000 when only pin 8 is on.

Error replies, to any line: "ERROR: <message>", where <message> is one of
  unknown command, unknown query, unexpected argument, missing argument, invalid argument, argument out of range,
  command too long, expander not responding, all pins switched off after an expander reset
The last one: on, off and status? first check that no expander has been reset since power-up or *RST, e.g. by a dip
in its supply. If one has, they switch every pin off, do nothing else, and reply with this error.
*/

#include <Wire.h>
#include <ctype.h>
#include <stdlib.h>
#include <string.h>


// ---------------------------------------------------------------------------------------------------------------
// Identification, reported by *IDN?. No field may contain a comma.
// ---------------------------------------------------------------------------------------------------------------
const char instrument_maker[] = "eMolMat";
const char instrument_model[] = "arduino_multiplexer_12_12_1";
const char firmware_version[] = "1.2";   // major.minor, see the template for when to raise each

// ---------------------------------------------------------------------------------------------------------------
// Serial communication
// ---------------------------------------------------------------------------------------------------------------
const long baud_rate = 115200;
const byte max_line_length = 64;   // longest accepted line, without its line ending

// ---------------------------------------------------------------------------------------------------------------
// Board-specific: serial number storage
// Boards with EEPROM keep the serial number at addresses 0 to 15, where it survives uploads of other sketches.
// Boards without EEPROM report "none". To support another board family, add its architecture here if it has an
// EEPROM library with EEPROM.read().
// ---------------------------------------------------------------------------------------------------------------
#if defined(ARDUINO_ARCH_AVR) || defined(ARDUINO_ARCH_MEGAAVR) || defined(ARDUINO_ARCH_RENESAS)
#include <EEPROM.h>
#define BOARD_HAS_EEPROM
#endif

const int serial_number_address = 0;
const byte serial_number_size = 16;   // up to 15 characters and a terminating null character

// ---------------------------------------------------------------------------------------------------------------
// Expanders
// Two MCP23017 I/O expanders, each with two 8-bit ports, A and B. The I2C address of each is set by its pins
// A2 A1 A0, each wired to GND (0) or 5V (1): address = 0x20 + A0 + 2*A1 + 4*A2.
// One Arduino pin is wired to the RESET input of both.
// ---------------------------------------------------------------------------------------------------------------
const byte expander_1 = 0x20;   // A2 A1 A0 to GND
const byte expander_2 = 0x21;   // A0 to 5V, A1 A2 to GND
const byte expanders[] = {expander_1, expander_2};
const byte number_of_expanders = sizeof(expanders) / sizeof(expanders[0]);
const byte expander_reset_pin = 2;                  // low resets both expanders
const unsigned long expander_reset_duration = 10;   // ms: reset held this long, then as long again to start up

// MCP23017 registers, in its power-up register addressing (IOCON.BANK = 0), where each port B register follows the
// same register of port A. A port number added to a port A register gives that port's register.
const byte IODIRA = 0x00;   // directions of the port A pins: bit 1 = input, 0 = output
const byte OLATA = 0x14;    // output latches of port A: bit 1 = output high, 0 = low
const byte port_A = 0;
const byte port_B = 1;

// ---------------------------------------------------------------------------------------------------------------
// Relays
// One TE Axicom IMB06CGR signal relay per pin, normally open, 12 V coil. Datasheet maxima: operate 3 ms, then contact
// bounce 5 ms; release 3 ms.
// ---------------------------------------------------------------------------------------------------------------
const unsigned long relay_settle_time = 10;   // ms waited after switching, before replying: operate + bounce, rounded up

// ---------------------------------------------------------------------------------------------------------------
// Pins
// One row per pin, numbered from 1 in this order: the expander output that switches its relay. High = pin on.
// ---------------------------------------------------------------------------------------------------------------
struct expander_output {
  byte expander;   // I2C address
  byte port;       // port_A or port_B
  byte bit;        // 0 to 7, i.e. GPA0 to GPA7 or GPB0 to GPB7
};
const expander_output pins[] = {
  {expander_1, port_A, 1},   // pin 1, channel 1
  {expander_1, port_B, 2},   // pin 2, channel 1
  {expander_1, port_A, 6},   // pin 3, channel 1
  {expander_1, port_A, 2},   // pin 4, channel 1
  {expander_1, port_B, 4},   // pin 5, channel 1
  {expander_1, port_B, 3},   // pin 6, channel 1
  {expander_1, port_B, 1},   // pin 7, channel 3
  {expander_2, port_B, 3},   // pin 8, channel 2
  {expander_2, port_B, 2},   // pin 9, channel 2
  {expander_2, port_A, 6},   // pin 10, channel 2
  {expander_2, port_A, 0},   // pin 11, channel 2
  {expander_2, port_B, 1},   // pin 12, channel 2
  {expander_2, port_A, 5},   // pin 13, channel 2
  {expander_1, port_A, 4},   // pin 14, channel 1
  {expander_1, port_A, 7},   // pin 15, channel 1
  {expander_1, port_A, 0},   // pin 16, channel 1
  {expander_1, port_A, 3},   // pin 17, channel 1
  {expander_1, port_A, 5},   // pin 18, channel 1
  {expander_1, port_B, 0},   // pin 19, channel 1
  {expander_2, port_A, 3},   // pin 20, channel 2
  {expander_2, port_A, 7},   // pin 21, channel 2
  {expander_2, port_A, 2},   // pin 22, channel 2
  {expander_2, port_A, 4},   // pin 23, channel 2
  {expander_2, port_B, 0},   // pin 24, channel 2
  {expander_2, port_A, 1},   // pin 25, channel 2
};
const byte number_of_pins = sizeof(pins) / sizeof(pins[0]);


void setup() {
  Wire.begin();
  initialise_instrument();   // safe state first, before the computer can send anything
  Serial.begin(baud_rate);
}

void loop() {
  if (read_line()) {
    handle_line();
  }
}

// The instrument's initial state. Called at power-up by setup(), and by *RST.
// A reboot and *RST must give the same state, so set every output and every state variable here: a variable left
// out would keep its value through *RST, though not through a reboot.
void initialise_instrument() {
  // a reset puts every expander register in its power-up state: all pins inputs, all latches low
  pinMode(expander_reset_pin, OUTPUT);
  digitalWrite(expander_reset_pin, LOW);
  delay(expander_reset_duration);
  digitalWrite(expander_reset_pin, HIGH);
  delay(expander_reset_duration);
  set_up_expanders();
}

// Commands change the instrument's state. A command sends nothing itself: handle_line() replies OK when it returns.
// If it fails, it calls set_error() and changes nothing, and handle_line() replies with the error instead.
void handle_command(const char *keyword, char *arguments) {
  byte pin_index;

  if (strcmp(keyword, "*RST") == 0) {
    if (check_no_arguments(arguments)) {
      initialise_instrument();
    }
  }
  else if (strcmp(keyword, "on") == 0) {
    if (parse_pin_number(arguments, pin_index) && check_expanders()) {
      switch_pin(pin_index, true);
    }
  }
  else if (strcmp(keyword, "off") == 0) {
    if (strcmp(arguments, "all") == 0) {
      if (check_expanders()) {
        switch_all_pins_off();
      }
    }
    else if (parse_pin_number(arguments, pin_index) && check_expanders()) {
      switch_pin(pin_index, false);
    }
  }
  else {
    set_error("unknown command");
  }
}

// Queries read the instrument's state. A query sends its value as one line with Serial.println().
// If it fails, it calls set_error() and sends nothing, and handle_line() replies with the error instead.
void handle_query(const char *keyword, char *arguments) {
  if (strcmp(keyword, "*IDN?") == 0) {
    if (check_no_arguments(arguments)) {
      reply_identification();
    }
  }
  else if (strcmp(keyword, "status?") == 0) {
    if (check_no_arguments(arguments) && check_expanders()) {
      reply_pin_states();
    }
  }
  else {
    set_error("unknown query");
  }
}

// ---------------------------------------------------------------------------------------------------------------
// Multiplexer functions, called from initialise_instrument(), handle_command() and handle_query().
// ---------------------------------------------------------------------------------------------------------------

// Reads a pin number, 1 to number_of_pins, into pin_index, which counts from 0 for the pins table.
// Returns false, and sets an error, if it isn't one.
bool parse_pin_number(const char *text, byte &pin_index) {
  long pin_number;
  if (!parse_integer(text, 1, number_of_pins, pin_number)) {
    return false;
  }
  pin_index = pin_number - 1;
  return true;
}

// Switches every pin off and makes the expander pins outputs, from their power-up state or after a reset.
void set_up_expanders() {
  // latches low before the expander pins become outputs, so that no relay switches on, even briefly
  switch_all_pins_off();
  for (byte index = 0; index < number_of_expanders; index++) {
    write_register(expanders[index], IODIRA + port_A, 0x00);
    write_register(expanders[index], IODIRA + port_B, 0x00);
  }
}

// Checks that no expander has been reset since set_up_expanders(), e.g. by a dip in its supply. A reset expander
// makes all its pins inputs, so it no longer drives its relays, whatever is then written to its latches, and
// status? would still read them as on. If one has been reset, sets every expander up again, which switches every pin
// off, and sets an error, so that the computer learns that its pins were switched off.
// Returns false, and sets an error, if an expander was reset or doesn't respond.
bool check_expanders() {
  for (byte index = 0; index < number_of_expanders; index++) {
    for (byte port = port_A; port <= port_B; port++) {
      byte directions;
      if (!read_register(expanders[index], IODIRA + port, directions)) {
        return false;
      }
      if (directions != 0x00) {
        set_up_expanders();
        set_error("all pins switched off after an expander reset");
        return false;
      }
    }
  }
  return true;
}

// Switches one pin on or off, leaving the others as they are: reads the latches of its port, changes its bit, and
// writes them back. Returns once the relay has settled.
void switch_pin(byte pin_index, bool on) {
  const expander_output &output = pins[pin_index];
  byte latches;
  if (read_register(output.expander, OLATA + output.port, latches)) {
    bitWrite(latches, output.bit, on ? 1 : 0);
    write_register(output.expander, OLATA + output.port, latches);
  }
  delay(relay_settle_time);
}

// Sets every latch low, which switches every pin off. Carries on to the other ports if one expander fails.
// Returns once the relays have settled.
void switch_all_pins_off() {
  for (byte index = 0; index < number_of_expanders; index++) {
    write_register(expanders[index], OLATA + port_A, 0x00);
    write_register(expanders[index], OLATA + port_B, 0x00);
  }
  delay(relay_settle_time);
}

// Sends the state of every pin, from pin 1, as one line of digits: 1 (on) or 0 (off), read back from the latches.
// Reads the latches of each port once, rather than once per pin, as every I2C read takes about 0.4 ms. Reads them all
// before sending anything, so that a failed read sends nothing but the error.
void reply_pin_states() {
  byte latches[number_of_expanders][2];   // [position in expanders][port]
  for (byte index = 0; index < number_of_expanders; index++) {
    for (byte port = port_A; port <= port_B; port++) {
      if (!read_register(expanders[index], OLATA + port, latches[index][port])) {
        return;
      }
    }
  }
  char states[number_of_pins + 1];   // +1 for the terminating null character
  for (byte index = 0; index < number_of_pins; index++) {
    const expander_output &output = pins[index];
    states[index] = bitRead(latches[expander_position(output.expander)][output.port], output.bit) ? '1' : '0';
  }
  states[number_of_pins] = '\0';
  Serial.println(states);
}

// Position of an expander's I2C address in expanders[]
byte expander_position(byte expander) {
  for (byte index = 0; index < number_of_expanders; index++) {
    if (expanders[index] == expander) {
      return index;
    }
  }
  return 0;   // not reached: every expander in pins[] is in expanders[]
}

// Writes value to one register of an expander. Returns false, and sets an error, if the expander doesn't
// acknowledge, e.g. if the relay board has no power.
bool write_register(byte expander, byte register_address, byte value) {
  Wire.beginTransmission(expander);
  Wire.write(register_address);
  Wire.write(value);
  if (Wire.endTransmission() != 0) {
    set_error("expander not responding");
    return false;
  }
  return true;
}

// Reads one register of an expander into value. Returns false, and sets an error, if the expander doesn't reply.
bool read_register(byte expander, byte register_address, byte &value) {
  Wire.beginTransmission(expander);
  Wire.write(register_address);
  // false: no stop, so the read follows as a repeated start. (size_t)1: the byte count type that every core's Wire
  // library accepts without an ambiguous overload.
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(expander, (size_t)1) != 1) {
    set_error("expander not responding");
    return false;
  }
  value = Wire.read();
  return true;
}


// ===============================================================================================================
// Protocol code, the same in every instrument. No changes needed below this line.
// ===============================================================================================================

char line[max_line_length + 1];   // the line being received, +1 for the terminating null character
bool line_too_long = false;       // the line was longer than max_line_length, so line holds only its beginning
const char *line_error = NULL;    // why the line being handled failed, or NULL if it hasn't

// Collects incoming characters into line. Returns true when a complete, non-empty line has arrived.
bool read_line() {
  static byte line_length = 0;

  while (Serial.available() > 0) {
    char character = Serial.read();
    if (character == '\r') {
      // ignored, so that lines ending in "\r\n" work too
    }
    else if (character != '\n') {
      if (line_length < max_line_length) {
        line[line_length] = character;
        line_length++;
      }
      else {
        line_too_long = true;   // keep reading to the end of the line, discarding the rest
      }
    }
    else if (line_length > 0) {
      line[line_length] = '\0';
      line_length = 0;
      return true;
    }
    // else: an empty line, ignored
  }
  return false;
}

// Handles one complete line and sends its one reply: the query's value, OK for a command, or "ERROR: <message>".
void handle_line() {
  line_error = NULL;
  bool is_query = false;

  if (line_too_long) {
    line_too_long = false;
    set_error("command too long");
  }
  else {
    char *keyword = line;
    char *arguments = split_at_first_space(keyword);   // keyword now ends at the first space
    size_t keyword_length = strlen(keyword);
    is_query = keyword_length > 0 && keyword[keyword_length - 1] == '?';
    if (is_query) {
      handle_query(keyword, arguments);
    }
    else {
      handle_command(keyword, arguments);
    }
  }

  if (line_error != NULL) {
    Serial.print("ERROR: ");
    Serial.println(line_error);
  }
  else if (!is_query) {
    Serial.println("OK");
  }
}

// Marks the line being handled as failed. handle_line() then replies "ERROR: <message>".
void set_error(const char *message) {
  line_error = message;
}

// ---------------------------------------------------------------------------------------------------------------
// Arguments
// ---------------------------------------------------------------------------------------------------------------

// Ends text at its first space and returns what follows the space, or an empty string if there is no space.
// Splits a line into its keyword and arguments, and splits several arguments from each other.
char *split_at_first_space(char *text) {
  char *space = strchr(text, ' ');
  if (space == NULL) {
    return text + strlen(text);
  }
  *space = '\0';
  return space + 1;
}

// For commands and queries without arguments. Returns false, and sets an error, if any were given.
bool check_no_arguments(const char *arguments) {
  if (arguments[0] != '\0') {
    set_error("unexpected argument");
    return false;
  }
  return true;
}

// Reads text as a whole decimal integer from minimum to maximum, into value.
// Returns false, and sets an error, if it isn't one; the command then does nothing.
bool parse_integer(const char *text, long minimum, long maximum, long &value) {
  if (text[0] == '\0') {
    set_error("missing argument");
    return false;
  }
  // only digits, with an optional minus sign: strtol on its own would also accept leading spaces and a plus sign
  const char *first_digit = (text[0] == '-') ? text + 1 : text;
  char *end_of_number;
  long number = strtol(text, &end_of_number, 10);
  if (!isdigit((unsigned char)*first_digit) || *end_of_number != '\0') {
    set_error("invalid argument");
    return false;
  }
  if (number < minimum || number > maximum) {
    set_error("argument out of range");
    return false;
  }
  value = number;
  return true;
}

// ---------------------------------------------------------------------------------------------------------------
// Identification
// ---------------------------------------------------------------------------------------------------------------
void reply_identification() {
  char serial_number[serial_number_size];
  read_serial_number(serial_number);
  Serial.print(instrument_maker);
  Serial.print(", ");
  Serial.print(instrument_model);
  Serial.print(", ");
  Serial.print(serial_number);
  Serial.print(", ");
  Serial.println(firmware_version);
}

// Reads the serial number written by set_board_serial.ino: 1 to 15 allowed characters and a null character.
// Gives "unset" if it was never written (erased EEPROM reads 0xFF), and "invalid" for anything else, so *IDN? never
// sends stray characters or a comma.
void read_serial_number(char *serial_number) {
#if defined(BOARD_HAS_EEPROM)
  byte first_byte = EEPROM.read(serial_number_address);
  if (first_byte == 0xFF || first_byte == 0) {
    strcpy(serial_number, "unset");
    return;
  }
  for (byte i = 0; i < serial_number_size; i++) {
    byte character = EEPROM.read(serial_number_address + i);
    serial_number[i] = character;
    if (character == 0) {
      return;   // complete, and every character before it was allowed
    }
    if (!is_serial_number_character(character)) {
      break;
    }
  }
  strcpy(serial_number, "invalid");   // a character that isn't allowed, or no null character within 16 bytes
#else
  strcpy(serial_number, "none");
#endif
}

// Letters, digits, '-' and '_'. set_board_serial.ino may accept fewer.
bool is_serial_number_character(byte character) {
  return (character >= 'A' && character <= 'Z') || (character >= 'a' && character <= 'z')
         || (character >= '0' && character <= '9') || character == '-' || character == '_';
}
