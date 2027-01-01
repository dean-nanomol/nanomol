/*
arduino_solenoid_shutter_L293D

Opens and closes solenoid shutters driven by an L293D chip. Each shutter's solenoid sits between the two outputs of
one L293D channel pair, which has an enable pin and two inputs. A short pulse on one input moves the shutter open, a
pulse on the other moves it closed. Between pulses both inputs are low, so no current flows and the solenoid holds
the shutter where it is.

Shutters are numbered from 1, in the order of the shutters table below. To add a shutter, add a row there.

Built from serial_communication_template, which describes the serial protocol in full: 115200 baud, the computer
ends every line with '\n', and every line gets exactly one reply line, OK for a command, the value for a query, or
"ERROR: <message>". The Python driver is nanomol/instruments/arduino_shutter_controller.py.

Commands and queries
*IDN?
  reply: eMolMat, arduino_solenoid_shutter_L293D, <serial number>, <firmware version>
    serial number : as written by set_board_serial.ino, or unset, invalid or none (see the template)
*RST
  puts the instrument in its initial state, the same as after power-up: every shutter enabled and closed
  reply: OK, after one solenoid pulse per shutter
open N
  N : int, shutter number, 1 to the number of shutters
  opens shutter N with one solenoid pulse
  reply: OK, once the pulse has ended
close N
  N : int, shutter number, 1 to the number of shutters
  closes shutter N with one solenoid pulse
  reply: OK, once the pulse has ended
open? N
  N : int, shutter number, 1 to the number of shutters
  reply: 1 (open) or 0 (closed), from the last open or close sent to shutter N. Nothing measures the shutter's
    real position.

Error replies, to any line: "ERROR: <message>", where <message> is one of
  unknown command, unknown query, unexpected argument, missing argument, invalid argument, argument out of range,
  command too long
*/

#include <ctype.h>
#include <stdlib.h>
#include <string.h>


// ---------------------------------------------------------------------------------------------------------------
// Identification, reported by *IDN?. No field may contain a comma.
// ---------------------------------------------------------------------------------------------------------------
const char instrument_maker[] = "eMolMat";
const char instrument_model[] = "arduino_solenoid_shutter_L293D";
const char firmware_version[] = "1.0";   // major.minor, see the template for when to raise each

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
// Shutters
// One row per shutter, numbered from 1 in this order: the pins connected to the enable pin and to the two inputs of
// the L293D channel pair that drives its solenoid.
// *RST closes every shutter one after the other, so keep the number of shutters times solenoid_pulse_duration well
// below the computer's 1 s wait for a reply.
// ---------------------------------------------------------------------------------------------------------------
struct shutter_pins {
  byte enable;
  byte open_input;    // pulsed high to open
  byte close_input;   // pulsed high to close
};
const shutter_pins shutters[] = {
  {2, 4, 3},   // shutter 1: the 635 nm laser shutter
};
const byte number_of_shutters = sizeof(shutters) / sizeof(shutters[0]);
const unsigned long solenoid_pulse_duration = 100;   // ms, long enough for the solenoid to move the shutter

bool shutter_is_open[number_of_shutters];   // after the last open or close sent to each shutter


void setup() {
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
  for (byte index = 0; index < number_of_shutters; index++) {
    // inputs low before enabling, so that no current flows until a pulse
    pinMode(shutters[index].open_input, OUTPUT);
    pinMode(shutters[index].close_input, OUTPUT);
    digitalWrite(shutters[index].open_input, LOW);
    digitalWrite(shutters[index].close_input, LOW);
    pinMode(shutters[index].enable, OUTPUT);
    digitalWrite(shutters[index].enable, HIGH);
    move_shutter(index, false);
  }
}

// Commands change the instrument's state. A command sends nothing itself: handle_line() replies OK when it returns.
// If it fails, it calls set_error() and changes nothing, and handle_line() replies with the error instead.
void handle_command(const char *keyword, char *arguments) {
  byte shutter_index;

  if (strcmp(keyword, "*RST") == 0) {
    if (check_no_arguments(arguments)) {
      initialise_instrument();
    }
  }
  else if (strcmp(keyword, "open") == 0) {
    if (parse_shutter_number(arguments, shutter_index)) {
      move_shutter(shutter_index, true);
    }
  }
  else if (strcmp(keyword, "close") == 0) {
    if (parse_shutter_number(arguments, shutter_index)) {
      move_shutter(shutter_index, false);
    }
  }
  else {
    set_error("unknown command");
  }
}

// Queries read the instrument's state. A query sends its value as one line with Serial.println().
// If it fails, it calls set_error() and sends nothing, and handle_line() replies with the error instead.
void handle_query(const char *keyword, char *arguments) {
  byte shutter_index;

  if (strcmp(keyword, "*IDN?") == 0) {
    if (check_no_arguments(arguments)) {
      reply_identification();
    }
  }
  else if (strcmp(keyword, "open?") == 0) {
    if (parse_shutter_number(arguments, shutter_index)) {
      Serial.println(shutter_is_open[shutter_index] ? 1 : 0);
    }
  }
  else {
    set_error("unknown query");
  }
}

// ---------------------------------------------------------------------------------------------------------------
// Shutter functions, called from initialise_instrument(), handle_command() and handle_query().
// ---------------------------------------------------------------------------------------------------------------

// Reads a shutter number, 1 to number_of_shutters, into shutter_index, which counts from 0 for the shutters table.
// Returns false, and sets an error, if it isn't one.
bool parse_shutter_number(const char *text, byte &shutter_index) {
  long shutter_number;
  if (!parse_integer(text, 1, number_of_shutters, shutter_number)) {
    return false;
  }
  shutter_index = shutter_number - 1;
  return true;
}

// Moves a shutter open or closed with one pulse through its solenoid. It pulses even if the shutter should already
// be there, since nothing measures its real position: it may have been moved by hand, or by a pulse before a reboot.
void move_shutter(byte shutter_index, bool open) {
  byte input_pin = open ? shutters[shutter_index].open_input : shutters[shutter_index].close_input;
  digitalWrite(input_pin, HIGH);
  delay(solenoid_pulse_duration);
  digitalWrite(input_pin, LOW);
  shutter_is_open[shutter_index] = open;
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
