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

    write sends a command and waits for its OK, query sends a query and returns its value (see serial_instrument).
    Both raise an error if the board replies with an error or doesn't reply in time.

    A driver inherits from this class, sets models (and firmware_major_version, once the sketch reaches 2.0), and
    sends its commands with write and its queries with query.
    """

    USB_IDs = ('2341',)           # vendor only: any board made by Arduino
    port_settings = {'baudrate': 115200,
                     'timeout': 1,          # s, longest wait for a reply
                     'write_timeout': 1 }   # s
    write_termination = '\n'
    read_termination = '\r\n'      # Serial.println
    command_reply = 'OK'
    id_query = '*IDN?'
    idn_maker = 'eMolMat'
    models = ()                   # names of the sketches this driver can drive, as reported by *IDN?
    firmware_major_version = 1    # the driver works with firmware <firmware_major_version>.x
    connect_timeout = 3           # s, boards like the Uno reboot when the port opens, and can't reply for 1-2 s
    idn_poll_interval = 0.3       # s

    def identify(self):
        """
        Waits for the board to answer *IDN?, then checks that it runs a sketch this driver can drive. Stores the
        sketch name, the board's serial number and the firmware version in self.model, self.serial_number and
        self.firmware_version.

        Returns
        identity : str
            the reply to *IDN?: maker, sketch name, serial number (or unset, invalid or none, see
            serial_communication_template) and firmware version major.minor, separated by commas
        """
        with self.lock:
            # end any half-received line left from before; its reply is discarded below, and *RST undoes its effect
            self.send('')
            self.instrument.timeout = self.idn_poll_interval
            try:
                identity = None
                time_limit = time.monotonic() + self.connect_timeout
                while identity is None and time.monotonic() < time_limit:
                    self.instrument.reset_input_buffer()
                    self.send(self.id_query)
                    try:
                        reply = self.read()
                    except TimeoutError:   # the board is still starting up: ask again
                        continue
                    if reply.count(',') == 3:
                        identity = reply
            finally:
                self.instrument.timeout = self.port_settings['timeout']
        if identity is None:
            raise TimeoutError('{}: no reply to *IDN? within {} s. Is the board running a sketch built from '
                               'serial_communication_template?'.format(self, self.connect_timeout))
        maker, model, serial_number, firmware_version = [field.strip() for field in identity.split(',')]
        found = '{} {} (serial number {}, firmware {})'.format(maker, model, serial_number, firmware_version)
        if maker != self.idn_maker or model not in self.models:
            raise RuntimeError('{}: found {}, which {} cannot drive. It drives: {}'.format(
                self.instrument.port, found, type(self).__name__, ', '.join(self.models)))
        if firmware_version.split('.')[0] != str(self.firmware_major_version):
            raise RuntimeError('{}: found {}, but {} needs firmware {}.x. Upload the matching sketch, or update '
                               'the driver'.format(self.instrument.port, found, type(self).__name__,
                                                   self.firmware_major_version))
        self.model, self.serial_number, self.firmware_version = model, serial_number, firmware_version
        return identity

    def initialise(self):
        """ Called on connecting: puts the board in its initial state """
        self.reset()

    def reset(self):
        """ puts the instrument in its initial state, the same as after power-up """
        self.write('*RST')

    def check_reply(self, line, reply):
        """ Raises an error if the board replied "ERROR: <message>" to line """
        if reply.startswith('ERROR'):
            raise RuntimeError('{} replied "{}" to "{}"'.format(self, reply, line))
        return reply
