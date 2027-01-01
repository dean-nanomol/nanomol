# Board serial numbers

Every serial number written to a board with `set_board_serial.ino`, so that no two boards get the same one.

## Rules
1. Before writing a board, take the next unused number for its type code, add its line to the serial numbers table
   below, and commit this file. Adding the line reserves the number.
2. Never reuse a serial number, not even one from a broken, lost or retired board: change its status to `retired`
   instead.
3. Use a type code from the type codes table. For a new kind of instrument, add its type code there first.
4. Label the board with its serial number.

Format: a type code of 1 to 11 uppercase letters or digits, starting with a letter, then `-`, then 3 digits counted
separately for each type code, e.g. `MUX-001`, `SHUT-002`.

## Type codes

| Type code | Kind of instrument          |
|-----------|-----------------------------|
| MUX       | Relay multiplexer           |
| SHUT      | Solenoid shutter controller |

## Serial numbers

Status is `in use` or `retired`.

| Serial number | Instrument                  | Board              | Written    | Status | Notes |
|---------------|-----------------------------|--------------------|------------|--------|-------|
| SHUT-001      | Solenoid shutter controller | Arduino Nano Every | 2026-12-18 | in use |       |
| MUX-001       | Relay multiplexer 12_12_1   | Arduino Nano Every | 2026-12-21 | in use |       |
