# -*- coding: utf-8 -*-
"""
Created on Wed Aug 16 12:10:44 2023

@author: deankos
"""

import threading
import pyvisa
from pyvisa.constants import AccessModes, StatusCode

class visa_instrument():
    """
    Base class for instruments controlled through VISA (USB, GPIB or LAN), with pyvisa. Commands and replies are python
    strings.

    A driver inherits from this class, sets the class attributes below to those of its instrument, and can override
    initialise.

    Connecting reserves the instrument for this program: a second program that tries to connect gets an error, instead
    of changing settings in the middle of a measurement. It then checks that the instrument is one the driver can drive
    (identify), and calls initialise. If either fails, the connection is closed again and the error is raised.

    write and query can be called from several threads. Each call holds self.lock until it is complete, so that another
    thread cannot send a command between a query and its reply. Use "with instrument.lock:" around a sequence of
    commands that must not be interrupted by commands from other threads.
    """

    timeout = 10             # s, longest wait for a reply
    id_query = '*IDN?'       # query that identifies the instrument
    id_reply_contains = ''   # text that the reply to id_query must contain, in small or capital letters

    def __init__(self, address):
        """
        address : str
            VISA address, for example 'USB0::0x05E6::0x2604::4101847::INSTR'. Run this file to see the addresses of
            the instruments connected to the computer.
        """
        self.address = address
        # reentrant lock: a thread already holding it, e.g. in a "with instrument.lock:" block, can take it again
        self.lock = threading.RLock()
        self.instrument = self.connect()
        try:
            self.instrument.clear()   # discards what a program that stopped halfway left unread
            self.identity = self.identify()
            self.initialise()
        except Exception:
            self.instrument.close()
            raise

    def __str__(self):
        """ driver and address, for messages, e.g. 'keithley_2600 at GPIB0::27::INSTR' """
        return '{} at {}'.format(type(self).__name__, self.address)

    def connect(self):
        """ Opens the connection, for this program only, and returns the pyvisa resource. """
        resource_manager = pyvisa.ResourceManager()
        # A script that runs again in the same console finds the connection of its previous run still open. pyvisa keeps
        # a list of open connections, but VISA may name them differently from address, so each one gets a note of it.
        for connection in resource_manager.list_opened_resources():
            if getattr(connection, 'opened_address', None) == self.address:
                connection.close()
        try:
            connection = resource_manager.open_resource(self.address, access_mode=AccessModes.exclusive_lock)
        except pyvisa.VisaIOError as error:
            if error.error_code in (StatusCode.error_resource_locked, StatusCode.error_resource_busy):
                raise RuntimeError('{} is in use by another program or Python console. Close that one first.'.format(
                    self)) from error
            raise
        connection.opened_address = self.address
        return connection

    def identify(self):
        """
        Checks that the instrument at the address is one this driver can drive, from its reply to id_query.

        Returns
        identity : str
            the reply to id_query
        """
        identity = self.query(self.id_query)
        if self.id_reply_contains.lower() not in identity.lower():
            raise RuntimeError('{} replied "{}" to "{}", which doesn\'t contain "{}". Is this the right address?'.format(
                self, identity, self.id_query, self.id_reply_contains))
        return identity

    def initialise(self):
        """ Called once connected and identified. A driver overrides it to put its instrument in a known state. """
        pass

    def write(self, command):
        """
        Sends a command.
        command : str
        """
        with self.lock:
            self.instrument.write(command)

    def query(self, query, duration=0):
        """
        Sends a query and returns its reply, without the line ending.

        query : str
        duration : float
            time in s that the instrument needs before it can reply, added to timeout
        """
        with self.lock:
            self.instrument.timeout = (self.timeout + duration) * 1000   # ms
            try:
                return self.instrument.query(query).rstrip()
            except BaseException:   # also if the user interrupts it
                self.discard_reply()
                raise

    def discard_reply(self):
        """ Called when a query fails: its reply could still arrive, and be taken for the reply to the next query. """
        try:
            self.instrument.clear()
        except pyvisa.Error:
            pass   # for example the cable is unplugged. The error of the query is the one to show

    def close(self):
        with self.lock:
            self.instrument.close()


if __name__ == '__main__' :

    for address in pyvisa.ResourceManager().list_resources():
        print(address)
