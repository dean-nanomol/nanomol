/*
set_board_serial

Writes a board's serial number to its EEPROM, once per board. Every instrument sketch built from
serial_communication_template reads it back and reports it in its *IDN? reply, so the computer can tell apart boards
running the same instrument sketch. The serial number stays in EEPROM when other sketches are uploaded.

This is a setup tool, not an instrument: it talks to a person through the Arduino Serial Monitor.

Serial number format: a type code, '-', then a 3-digit number counted separately for each type, e.g. MUX-001,
SHUT-002.
  type code : 1 to 11 uppercase letters or digits, starting with a letter, naming the kind of instrument
  number    : exactly 3 digits
It is stored at EEPROM addresses 0 to 15, followed by a null character.
serial_numbers.md, in this folder, lists the type codes and every serial number already used.

How to give a board its serial number
1. Switch off or disconnect whatever the board controls: while this sketch runs, the instrument's outputs are not
   driven.
2. Take the next unused serial number from serial_numbers.md, add its line there and commit it, following the rules
   in that file.
3. Write the board's serial number in new_serial_number below (PLACEHOLDER), then upload this sketch.
4. Open the Serial Monitor at 115200 baud, with "Newline". It shows the stored serial number and the one to write.
   To see this again, type the word "show" in the Serial Monitor's message box and send it, e.g. if the board didn't
   restart when the Serial Monitor opened.
5. Type the word "write" in the Serial Monitor's message box and send it. The sketch then writes the serial number,
   reads it back and shows it.
6. Upload the instrument's sketch again, check that *IDN? reports the serial number, and put a label with the same
   serial number on the board.

Nothing is written unless new_serial_number holds a valid serial number and you send "write", so uploading this sketch
or restarting the board never changes the EEPROM by itself. Only bytes that differ are written: each EEPROM byte
survives about 100,000 writes, far more than a serial number ever needs.
*/

#include <ctype.h>
#include <string.h>

// ---------------------------------------------------------------------------------------------------------------
// PLACEHOLDER: this board's serial number, the next unused one in serial_numbers.md, e.g. "MUX-001" or "SHUT-002".
// Left empty, nothing can be written.
// ---------------------------------------------------------------------------------------------------------------
const char new_serial_number[] = "";

// ---------------------------------------------------------------------------------------------------------------
// Board-specific: serial number storage, the same as in serial_communication_template
// ---------------------------------------------------------------------------------------------------------------
#if defined(ARDUINO_ARCH_AVR) || defined(ARDUINO_ARCH_MEGAAVR) || defined(ARDUINO_ARCH_RENESAS)
#include <EEPROM.h>
#define BOARD_HAS_EEPROM
#endif

const int serial_number_address = 0;
const byte serial_number_size = 16;    // up to 15 characters and a terminating null character
const byte serial_number_digits = 3;
const byte max_type_code_length = serial_number_size - 1 - 1 - serial_number_digits;   // 11: leaves room for '-'

const long baud_rate = 115200;
const byte max_line_length = 15;       // longer than any command of this sketch
char line[max_line_length + 1];


void setup() {
  Serial.begin(baud_rate);
  show_serial_numbers();
}

void loop() {
  if (read_line()) {
    if (strcmp(line, "write") == 0) {
      write_serial_number();
    }
    else {
      show_serial_numbers();   // "show", or anything else
    }
  }
}

// Shows the stored serial number, the one in new_serial_number, and what sending "write" would do.
void show_serial_numbers() {
  Serial.println();
  Serial.println(F("set_board_serial"));
#if defined(BOARD_HAS_EEPROM)
  char stored_serial_number[serial_number_size];
  read_serial_number(stored_serial_number);
  Serial.print(F("  stored serial number : "));
  Serial.println(stored_serial_number);
  Serial.print(F("  new serial number    : "));
  if (new_serial_number[0] == '\0') {
    Serial.println(F("none"));
    Serial.println(F("To write one, set new_serial_number at the top of this sketch to the next unused serial number "
                     "in serial_numbers.md, and upload it again."));
    return;
  }
  Serial.println(new_serial_number);
  const char *format_problem = check_serial_number_format(new_serial_number);
  if (format_problem != NULL) {
    print_format_problem(format_problem);
  }
  else if (strcmp(stored_serial_number, new_serial_number) == 0) {
    Serial.println(F("This serial number is already stored: nothing to write."));
  }
  else {
    Serial.print(F("Type \"write\" and send it to store "));
    Serial.print(new_serial_number);
    if (strcmp(stored_serial_number, "invalid") == 0) {
      Serial.print(F(", replacing the unrecognised data stored there"));
    }
    else if (strcmp(stored_serial_number, "unset") != 0) {
      Serial.print(F(", replacing "));
      Serial.print(stored_serial_number);
    }
    Serial.println(F(". Send \"show\" to see this again."));
  }
#else
  Serial.println(F("This board has no EEPROM, so it can't store a serial number."));
  Serial.println(F("Instrument sketches on it report the serial number \"none\"."));
#endif
}

// Writes new_serial_number to EEPROM if it is valid, reads it back and shows it.
void write_serial_number() {
#if defined(BOARD_HAS_EEPROM)
  if (new_serial_number[0] == '\0') {
    Serial.println(F("Nothing written: new_serial_number is empty."));
    return;
  }
  const char *format_problem = check_serial_number_format(new_serial_number);
  if (format_problem != NULL) {
    Serial.println(F("Nothing written."));
    print_format_problem(format_problem);
    return;
  }
  char stored_serial_number[serial_number_size];
  read_serial_number(stored_serial_number);
  if (strcmp(stored_serial_number, new_serial_number) == 0) {
    Serial.println(F("Nothing written: this serial number is already stored."));
    return;
  }

  // EEPROM.update() writes a byte only if it differs, so an unchanged byte costs no EEPROM wear
  size_t length = strlen(new_serial_number);
  for (size_t i = 0; i <= length; i++) {   // <= length: include the terminating null character
    EEPROM.update(serial_number_address + i, new_serial_number[i]);
  }

  read_serial_number(stored_serial_number);
  Serial.print(F("Written. Stored serial number read back: "));
  Serial.println(stored_serial_number);
  if (strcmp(stored_serial_number, new_serial_number) == 0) {
    Serial.println(F("Done. Now upload the instrument's sketch again, check that *IDN? reports this serial number, "
                     "and label the board."));
  }
  else {
    Serial.println(F("ERROR: the value read back differs from the one written. The EEPROM may be faulty."));
  }
#else
  Serial.println(F("Nothing written: this board has no EEPROM."));
#endif
}

void print_format_problem(const char *format_problem) {
  Serial.print(F("This serial number can't be used: "));
  Serial.println(format_problem);
  Serial.println(F("Format: a type code of 1 to 11 uppercase letters or digits, starting with a letter, then '-', "
                   "then 3 digits, e.g. MUX-001."));
}

// Checks text against the serial number format above. Returns NULL if it fits, otherwise what is wrong with it.
const char *check_serial_number_format(const char *text) {
  const char *hyphen = strchr(text, '-');
  if (hyphen == NULL) {
    return "it has no '-'";
  }
  size_t type_code_length = hyphen - text;
  if (type_code_length == 0) {
    return "the type code before '-' is missing";
  }
  if (type_code_length > max_type_code_length) {
    return "the type code before '-' is longer than 11 characters";
  }
  if (!isupper((unsigned char)text[0])) {
    return "the type code must start with an uppercase letter";
  }
  for (size_t i = 0; i < type_code_length; i++) {
    if (!isupper((unsigned char)text[i]) && !isdigit((unsigned char)text[i])) {
      return "the type code may only contain uppercase letters and digits";
    }
  }
  const char *number = hyphen + 1;
  if (strlen(number) != serial_number_digits) {
    return "the number after '-' must have exactly 3 digits";
  }
  for (byte i = 0; i < serial_number_digits; i++) {
    if (!isdigit((unsigned char)number[i])) {
      return "the number after '-' must have exactly 3 digits";
    }
  }
  return NULL;
}

// Collects incoming characters into line. Returns true when a complete, non-empty line has arrived.
// A line too long for any command of this sketch is cut short, and then shows the serial numbers like any other line.
bool read_line() {
  static byte line_length = 0;

  while (Serial.available() > 0) {
    char character = Serial.read();
    if (character == '\r') {
      // ignored, so that the "Both NL & CR" line ending works too
    }
    else if (character != '\n') {
      if (line_length < max_line_length) {
        line[line_length] = character;
        line_length++;
      }
    }
    else if (line_length > 0) {
      line[line_length] = '\0';
      line_length = 0;
      return true;
    }
  }
  return false;
}

#if defined(BOARD_HAS_EEPROM)
// The same as in serial_communication_template, so this sketch shows what *IDN? will report.
// Reads the stored serial number: 1 to 15 allowed characters and a null character. Gives "unset" if it was never
// written (erased EEPROM reads 0xFF), and "invalid" for anything else.
void read_serial_number(char *serial_number) {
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
}

// Letters, digits, '-' and '_', as in serial_communication_template. New serial numbers use fewer.
bool is_serial_number_character(byte character) {
  return (character >= 'A' && character <= 'Z') || (character >= 'a' && character <= 'z')
         || (character >= '0' && character <= '9') || character == '-' || character == '_';
}
#endif
