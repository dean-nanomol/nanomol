/*
serial_communication_template

Reference and starting point for every Arduino instrument of the eMolMat team. It runs as it is on the common
Arduino boards (Uno, Nano, Micro, Mega, Nano Every, Uno R4, Due) and implements the serial protocol below, so that
every instrument talks to the computer in the same way. A new instrument only adds its own hardware code, commands
and queries.

How to make a new instrument from this template
1. Copy this folder. Rename the folder and the .ino file to the instrument's name, e.g. arduino_light_switch.
2. Set instrument_model to that same name, and firmware_version to "1.0".
3. Search this file for PLACEHOLDER. Each one marks example code to replace with the instrument's own.
   Everything else is the shared protocol and should not need changes.
4. Replace the example commands and queries in the list below with the instrument's own, including any new error
   messages, and mirror the list in the docstring of the instrument's Python driver.
5. Later changes: raise the minor firmware version when commands are added, and the major version for changes that
   break the Python driver.

Serial protocol (the same for every instrument)
- 115200 baud. The computer ends every line with '\n'; '\r' is ignored. The board ends every reply with "\r\n"
  (Serial.println).
- Every line gets exactly one reply line, and the computer waits for it before sending the next line:
    a command, e.g. "example_output 1", replies OK once it has finished
    a query, whose keyword ends in '?', e.g. "example_output?", replies with its value
    a line that fails replies "ERROR: <message>" and changes nothing
- Empty lines are the one exception: they are ignored and get no reply. When the computer connects, it can send a bare
  '\n' to end any half-received line left from before and discard that line's reply; the *RST that follows undoes
  whatever that line did.
- The board never sends anything else: no start-up message, no echo, no debug prints. An extra line would be read by
  the computer as the reply to its next line.
- A line is a keyword followed by its arguments, if any, separated by single spaces. Keywords match exactly,
  including upper and lower case. Integer arguments are whole decimal numbers within an allowed range.
- A line longer than max_line_length characters is discarded whole and replies "ERROR: command too long".
  A truncated command is never executed.
- A command replies once it has finished, so keep commands short: the computer stops waiting for a reply after about
  1 s. For a longer action, start it, reply OK, finish it from loop(), and add a query that reports whether it is
  still busy.
- The instrument has one defined initial state, set by initialise_instrument() at power-up and by *RST. The Python
  driver sends *RST every time it connects, so every experiment starts from the same state, whether or not opening
  the port rebooted the board (some boards reboot, others don't).
- EEPROM addresses 0 to 15 hold the board's serial number, written by set_board_serial.ino. Don't use them.

Commands and queries
*IDN?
  reply: eMolMat, <model>, <serial number>, <firmware version>
    model : the sketch name
    serial number : as written by set_board_serial.ino, or
      unset   : never written
      invalid : the EEPROM holds something else, e.g. data from another sketch
      none    : the board has no EEPROM (e.g. Due)
*RST
  puts the instrument in its initial state, the same as after power-up
  reply: OK
example_output N                        (PLACEHOLDER)
  N : int, 0 (off) or 1 (on)
  switches the example output, the board's built-in LED
  reply: OK
example_output?                         (PLACEHOLDER)
  reply: 0 (off) or 1 (on)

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
const char instrument_model[] = "serial_communication_template";   // PLACEHOLDER: the sketch name
const char firmware_version[] = "1.0";                              // PLACEHOLDER: major.minor, see step 5 above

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
// PLACEHOLDER: instrument hardware and state
// Pin assignments, constants and state variables. Every state variable must be set in initialise_instrument().
// ---------------------------------------------------------------------------------------------------------------
const byte example_output_pin = LED_BUILTIN;
bool example_output_is_on;


void setup() {
  // PLACEHOLDER: one-off start-up of libraries the instrument uses, e.g. Wire.begin() for I2C.
  // Anything that must also happen on *RST goes in initialise_instrument() instead.

  initialise_instrument();   // safe state first, before the computer can send anything
  Serial.begin(baud_rate);
}

void loop() {
  if (read_line()) {
    handle_line();
  }

  // PLACEHOLDER: anything the instrument must do continuously, e.g. ending a timed pulse.
  // Keep it short, and use millis() instead of long delay() calls: incoming lines are only read between passes
  // through loop(), and some boards buffer only 64 incoming characters.
}

// The instrument's initial state. Called at power-up by setup(), and by *RST.
// A reboot and *RST must give the same state, so set every output and every state variable here: a variable left
// out would keep its value through *RST, though not through a reboot.
void initialise_instrument() {
  // PLACEHOLDER: put every output in its safe state (relays off, shutters closed, ...) and set every state variable.
  // Re-initialise attached chips here too, so they also start from a known state.
  pinMode(example_output_pin, OUTPUT);
  set_example_output(false);
}

// Commands change the instrument's state. A command sends nothing itself: handle_line() replies OK when it returns.
// If it fails, it calls set_error() and changes nothing, and handle_line() replies with the error instead.
void handle_command(const char *keyword, char *arguments) {
  long value;

  if (strcmp(keyword, "*RST") == 0) {
    if (check_no_arguments(arguments)) {
      initialise_instrument();
    }
  }
  // PLACEHOLDER: the instrument's own commands, one "else if" each.
  // For several arguments, split them with split_at_first_space(arguments) and parse each one.
  else if (strcmp(keyword, "example_output") == 0) {
    if (parse_integer(arguments, 0, 1, value)) {
      set_example_output(value == 1);
    }
  }
  else {
    set_error("unknown command");
  }
}

// Queries read the instrument's state. A query sends its value as one line with Serial.println().
// If it fails, it calls set_error() and sends nothing, and handle_line() replies with the error instead.
// Queries can take arguments in the same way as commands, e.g. "relay? 5".
void handle_query(const char *keyword, char *arguments) {
  if (strcmp(keyword, "*IDN?") == 0) {
    if (check_no_arguments(arguments)) {
      reply_identification();
    }
  }
  // PLACEHOLDER: the instrument's own queries, one "else if" each.
  else if (strcmp(keyword, "example_output?") == 0) {
    if (check_no_arguments(arguments)) {
      Serial.println(example_output_is_on ? 1 : 0);
    }
  }
  else {
    set_error("unknown query");
  }
}

// ---------------------------------------------------------------------------------------------------------------
// PLACEHOLDER: the instrument's own functions, called from initialise_instrument(), handle_command() and
// handle_query(). Keep the hardware code here, apart from the protocol code.
// ---------------------------------------------------------------------------------------------------------------
void set_example_output(bool on) {
  digitalWrite(example_output_pin, on ? HIGH : LOW);
  example_output_is_on = on;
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
