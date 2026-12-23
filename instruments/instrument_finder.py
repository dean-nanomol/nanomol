# -*- coding: utf-8 -*-
"""
Finds the instruments connected to this computer, so that no address has to be written in the code. Run this file to
list them.

Every USB serial port is tried with one driver after the other, until one recognises its instrument by the reply to its
identification query. So are the VISA addresses. The drivers with the USB ID of the port go first: that is faster, and
opening the port of an Arduino restarts the board (multiplexer pins switch off, shutters close), which would otherwise
happen for every wrong driver. The search changes nothing else, and doesn't disturb an instrument that another program
is using.

To add an instrument to the search, add its driver to instrument_names.
"""

import time
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
import pyvisa
import serial
from serial.tools import list_ports
from nanomol.instruments.arduino_instrument import arduino_instrument
from nanomol.instruments.arduino_multiplexer_12_12_1 import arduino_multiplexer_12_12_1
from nanomol.instruments.arduino_shutter_controller import arduino_shutter_controller
from nanomol.instruments.keithley_2600 import keithley_2600
from nanomol.instruments.newport_CONEX_MFA_CC import newport_CONEX_MFA_CC
from nanomol.instruments.optosigma_GSC_01 import optosigma_GSC_01
from nanomol.instruments.serial_instrument import serial_instrument
from nanomol.instruments.tenma_72_2705 import tenma_72_2705
from nanomol.instruments.thorlabs_MCLS1 import thorlabs_MCLS1

# {driver: name shown for its instrument}, where 0 is the driver object, with what it has read from the instrument. The
# drivers are tried in this order. Those for Arduinos go last, because they wait longest for a reply
instrument_names = {keithley_2600: 'Keithley {0.model} {0.serial_number}',
                    newport_CONEX_MFA_CC: 'CONEX {0.stage_id}',
                    optosigma_GSC_01: 'GSC-01',
                    thorlabs_MCLS1: 'MCLS1',
                    tenma_72_2705: '{0.identity}',
                    arduino_shutter_controller: '{0.serial_number}',
                    arduino_multiplexer_12_12_1: '{0.serial_number}'}
serial_drivers = [driver for driver in instrument_names if issubclass(driver, serial_instrument)]
visa_drivers = [driver for driver in instrument_names if driver not in serial_drivers]

# s, instead of the time limits of the drivers, because a wrong driver gets no reply. The slowest reply took 0.04 s
reply_time_limit = 0.3
pause_after_line_end = 0.05    # s, see line_end_first in identify

found_instrument = namedtuple('found_instrument', 'name address driver identified')


def find_instruments():
    """
    Searches the USB serial ports and the VISA addresses (USB, GPIB and LAN) of this computer. Takes about 2 s, or 5 s
    if an instrument doesn't reply, for example because it is switched off.

    Returns
    instruments : list of found_instrument
        name, address and driver class of each instrument, sorted by name. Use driver(address) to connect to it.
        identified is a disconnected driver object, with what it has read, for example the channels of a Keithley
    problems : list of str
        for each address where no instrument was identified, the reason
    """
    drivers_to_try = {}    # {address: drivers}
    for port in list_ports.comports():
        if port.vid is not None:    # only USB: opening the port of a Bluetooth device can take many seconds
            USB_ID = '{:04X}:{:04X}'.format(port.vid, port.pid)
            first = [driver for driver in serial_drivers if USB_ID.startswith(driver.USB_IDs)]
            drivers_to_try[port.device] = first + [driver for driver in serial_drivers if driver not in first]
    for address in pyvisa.ResourceManager().list_resources():
        if not address.startswith('ASRL'):    # the COM ports again
            drivers_to_try[address] = visa_drivers

    with ThreadPoolExecutor(max_workers=len(drivers_to_try) or 1) as pool:    # all addresses at the same time
        results = list(pool.map(find_instrument, drivers_to_try.keys(), drivers_to_try.values()))
    instruments = sorted(result for result in results if isinstance(result, found_instrument))
    problems = [result for result in results if isinstance(result, str)]
    return instruments, problems


def find_instrument(address, drivers):
    """
    Tries drivers on one address, until one of them recognises its instrument.

    Returns
    result : found_instrument or str
        the instrument, or the reason why none was identified
    """
    errors = []
    for driver in drivers:
        try:
            instrument = identify(driver, address, line_end_first=driver in serial_drivers and len(errors) > 0)
            return found_instrument(instrument_names[driver].format(instrument), address, driver, instrument)
        except (RuntimeError, OSError, pyvisa.Error) as error:    # OSError: no reply, or any other serial port error
            if 'PermissionError' in str(error) or 'in use' in str(error):    # from pyserial, or visa_instrument
                return '{}: in use by another program or Python console'.format(address)
            errors.append(error)
            if issubclass(driver, arduino_instrument) and isinstance(error, TimeoutError):
                break    # the other Arduino drivers ask the same question, so they would get no reply either
    replies = [str(error) for error in errors if not isinstance(error, (TimeoutError, serial.SerialTimeoutException))]
    if not replies:
        return '{}: no reply. Is the instrument switched on?'.format(address)
    return '\n    '.join(['{}: not identified'.format(address)] + replies)


def identify(driver, address, line_end_first):
    """
    Connects with a driver only to identify the instrument, and closes the connection again. Raises an error if it isn't
    an instrument of this driver.

    line_end_first : bool
        True sends a line end before the identification query. The query of a wrong driver, sent at another baud rate,
        can leave a few wrong characters in the instrument, and the line end keeps them out of the next query. Without
        it, the MCLS1 doesn't recognise its own query

    Returns
    instrument : driver
        disconnected, but with what it has read from the instrument, such as its serial number
    """
    class identified_only(driver):
        """ without initialise, which turns off the outputs of a Keithley """
        timeout = reply_time_limit                                               # of a visa_instrument
        port_settings = {**getattr(driver, 'port_settings', {}),
                         'timeout': reply_time_limit, 'write_timeout': reply_time_limit}    # of a serial_instrument

        def initialise(self):
            pass

        def identify(self):
            if line_end_first:
                self.send('')
                time.sleep(pause_after_line_end)
            return super().identify()

    identified_only.__name__ = driver.__name__    # for the error messages
    instrument = identified_only(address)
    instrument.instrument.close()    # only the connection: the close of a Keithley turns off its outputs
    return instrument


if __name__ == '__main__' :

    instruments, problems = find_instruments()
    for instrument in instruments:
        print('{0.name:42}{0.address:42}{0.driver.__name__}'.format(instrument))
    for problem in problems:
        print(problem)
