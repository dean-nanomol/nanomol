# -*- coding: utf-8 -*-
"""
Base class for the eMolMat Arduino instruments.
"""

import time
from nanomol.instruments.serial_instrument import serial_instrument

class arduino_instrument(serial_instrument):
    """
    Base class for Arduino instruments whose sketch is built from
    nanomol/instruments/arduino/serial_communication_template, which defines the serial protocol: every line sent
    gets exactly one reply line, OK for a command, the value for a query, or "ERROR: <message>".

    Connecting identifies the board with *IDN?, checks that it runs a sketch this driver can drive, and puts it in its
    initial state with *RST, so that every experiment starts from the same state.

    write sends a command and waits for its OK, query sends a query and returns its value. Both raise an error if
    the board replies with an error or doesn't reply in time, so that an experiment stops instead of carrying on
    with an instrument in the wrong state.

    A driver inherits from this class, sets models (and firmware_major_version, once the sketch reaches 2.0), and
    sends its commands with write and its queries with query.
    """

    port_settings = {'baudrate': 115200,
                     'timeout': 1,          # s, longest wait for a reply
                     'write_timeout': 1 }   # s
    termination_character = '\n'
    idn_maker = 'eMolMat'
    models = ()                   # names of the sketches this driver can drive, as reported by *IDN?
    firmware_major_version = 1    # the driver works with firmware <firmware_major_version>.x
    connect_timeout = 3           # s, boards like the Uno reboot when the port opens, and can't reply for 1-2 s
    idn_poll_interval = 0.3       # s

    def __init__(self, port):
        """
        port : str
            Communication port to open, for example 'COM7'
        """
        super().__init__(port=port, port_settings=self.port_settings,
                         termination_character=self.termination_character)
        try:
            self.model, self.serial_number, self.firmware_version = self.identify()
            self.reset()
        except Exception:
            self.close()
            raise

    def identify(self):
        """
        Waits for the board to answer *IDN?, then checks that it runs a sketch this driver can drive.

        Returns
        model : str
            sketch name
        serial_number : str
            the board's serial number, or unset, invalid or none (see serial_communication_template)
        firmware_version : str
            major.minor
        """
        port = self.instrument.port
        with self.lock:
            # end any half-received line left from before; its reply is discarded below, and *RST undoes its effect
            super().write('')
            self.instrument.timeout = self.idn_poll_interval
            try:
                fields = None
                time_limit = time.monotonic() + self.connect_timeout
                while fields is None and time.monotonic() < time_limit:
                    self.reset_input_buffer()
                    super().write('*IDN?')
                    reply = self.instrument.read_until(expected=b'\n').decode(errors='replace')
                    if reply.endswith('\n') and reply.count(',') == 3:
                        fields = [field.strip() for field in reply.split(',')]
            finally:
                self.instrument.timeout = self.port_settings['timeout']
        if fields is None:
            raise TimeoutError('{}: no reply to *IDN? within {} s. Is the board running a sketch built from '
                               'serial_communication_template?'.format(port, self.connect_timeout))
        maker, model, serial_number, firmware_version = fields
        found = '{} {} (serial number {}, firmware {})'.format(maker, model, serial_number, firmware_version)
        if maker != self.idn_maker or model not in self.models:
            raise RuntimeError('{}: found {}, which {} cannot drive. It drives: {}'.format(
                port, found, type(self).__name__, ', '.join(self.models)))
        if firmware_version.split('.')[0] != str(self.firmware_major_version):
            raise RuntimeError('{}: found {}, but {} needs firmware {}.x. Upload the matching sketch, or update '
                               'the driver'.format(port, found, type(self).__name__, self.firmware_major_version))
        return model, serial_number, firmware_version

    def reset(self):
        """ puts the instrument in its initial state, the same as after power-up """
        self.write('*RST')

    def write(self, command):
        """
        Sends a command and waits until the board replies OK, once the command has finished.
        command : str
        """
        reply = self.send_line(command)
        if reply != 'OK':
            raise RuntimeError('{}: {} replied "{}" to "{}", instead of OK'.format(
                self.instrument.port, self.model, reply, command))

    def query(self, query):
        """
        Sends a query and returns the board's reply.
        query : str
            keyword ending in '?', and its arguments if any
        """
        return self.send_line(query)

    def send_line(self, line):
        """ Sends one line and returns its one reply line. Raises an error if the reply is an error or never comes. """
        with self.lock:
            self.reset_input_buffer()   # anything waiting is stale, e.g. a reply that came after its time limit
            super().write(line)
            reply = self.instrument.read_until(expected=b'\n').decode(errors='replace')
        if not reply.endswith('\n'):
            raise TimeoutError('{}: no complete reply from {} to "{}" within {} s, received "{}"'.format(
                self.instrument.port, self.model, line, self.instrument.timeout, reply))
        reply = reply.rstrip()
        if reply.startswith('ERROR'):
            raise RuntimeError('{}: {} replied "{}" to "{}"'.format(self.instrument.port, self.model, reply, line))
        return reply
