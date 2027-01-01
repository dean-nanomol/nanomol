# -*- coding: utf-8 -*-
"""
Created on Wed Oct 18 16:59:42 2023

@author: deankos
"""

import threading
import serial

class serial_instrument():
    """
    Base class for instruments on a serial port (RS-232, or USB with a virtual COM port), through pyserial. Commands
    and replies are python strings: line endings are added and removed here.

    A driver inherits from this class and declares its instrument's protocol in the class attributes below. It sends
    commands with write and queries with query, and can override the hooks check_reply and initialise.

    Connecting opens the port, checks that the instrument on it is one the driver can drive (identify), then calls
    initialise. If either fails, the port is closed again and the error is raised.

    query discards stale input before sending, and raises an error if the reply is missing, incomplete, or reports an
    error. So does write, for instruments that reply to commands. An experiment then stops, instead of carrying on with
    wrong values or an instrument in the wrong state.

    Every method can be called from several threads. Each call holds self.lock until it is complete, so that another
    thread cannot send a line between the write and the read of a query, and each query reads its own reply. Use
    "with instrument.lock:" around a sequence of commands that must not be interrupted by commands from other threads.
    """

    USB_IDs = ()                # of its USB chip, 'vendor:product' or only 'vendor', for example ('0403:6001',).
                                # instrument_finder tries this driver first on ports with one of these IDs
    port_settings = {'baudrate': 9600,     # passed to serial.Serial, see the pyserial documentation
                     'timeout': 1,         # s, longest wait for a reply
                     'write_timeout': 1 }  # s, longest wait to send, e.g. while flow control holds sending back
    write_termination = '\n'    # added to every line sent
    read_termination = '\n'     # ends every reply
    command_reply = None        # reply to an accepted command, as check_reply returns it, e.g. 'OK';
                                # None if the instrument doesn't reply to commands
    id_query = None             # query that identifies the instrument; None skips identification
    id_reply_contains = ''      # text that the reply to id_query must contain

    def __init__(self, port):
        """
        port : str
            communication port to open, for example 'COM6'
        """
        self.instrument = serial.Serial(port, **self.port_settings)
        # reentrant lock: a thread already holding it, e.g. in a "with instrument.lock:" block, can take it again
        self.lock = threading.RLock()
        try:
            self.identity = self.identify()
            self.initialise()
        except Exception:
            self.close()
            raise

    def __str__(self):
        """ driver and port, for messages, e.g. 'newport_CONEX_MFA_CC on COM6' """
        return '{} on {}'.format(type(self).__name__, self.instrument.port)

    def identify(self):
        """
        Checks that the instrument on the port is one this driver can drive, from its reply to id_query.

        Returns
        identity : str
            the reply to id_query, or None if the driver has no id_query
        """
        if self.id_query is None:
            return None
        identity = self.query(self.id_query)
        if self.id_reply_contains not in identity:
            raise RuntimeError('{} replied "{}" to "{}", which doesn\'t contain "{}". Is this the right port?'.format(
                self, identity, self.id_query, self.id_reply_contains))
        return identity

    def initialise(self):
        """ Called once connected and identified. A driver overrides it to put its instrument in a known state. """
        pass

    def write(self, command):
        """
        Sends a command. If the instrument replies to commands, waits for the reply, and raises an error unless it is
        command_reply.
        command : str
        """
        if self.command_reply is None:
            self.send(command)
        else:
            reply = self.query(command)
            if reply != self.command_reply:
                raise RuntimeError('{} replied "{}" to "{}", instead of "{}"'.format(
                    self, reply, command, self.command_reply))

    def query(self, query):
        """
        Sends a query and returns its reply, as check_reply returns it.
        query : str
        """
        with self.lock:
            self.instrument.reset_input_buffer()   # discard stale input, e.g. a reply that came after its time limit
            self.send(query)
            reply = self.read()
        return self.check_reply(query, reply)

    def check_reply(self, line, reply):
        """
        Hook for drivers: raises an error if reply reports one, and returns the part of reply that query returns,
        e.g. without an echo of line. Returns reply unchanged unless a driver overrides it.

        line : str
            the command or query sent
        reply : str
            its reply, without read_termination
        """
        return reply

    def send(self, line):
        """
        Sends one line, adding write_termination, and reads nothing. Drivers send through write and query, which also
        read and check the reply.
        line : str
        """
        with self.lock:
            self.instrument.write((line + self.write_termination).encode('latin-1'))

    def read(self):
        """
        Reads one reply, up to read_termination, and returns it without read_termination. Raises TimeoutError if
        read_termination doesn't arrive within the port's timeout.
        """
        with self.lock:
            reply = self.instrument.read_until(expected=self.read_termination.encode('latin-1'))
        # latin-1 turns each byte into one character, so a noise byte can't raise an error, and a byte that is a value,
        # like the Tenma status byte, keeps it: ord(character)
        reply = reply.decode('latin-1')
        if not reply.endswith(self.read_termination):
            raise TimeoutError('{}: no complete reply within {} s, received {!r}'.format(
                self, self.instrument.timeout, reply))
        return reply[:-len(self.read_termination)]

    def close(self):
        with self.lock:
            self.instrument.close()
