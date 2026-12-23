# -*- coding: utf-8 -*-
"""
Created on Wed Aug 16 14:47:39 2023

@author: deankos
"""

import math
import os
import threading
import pyvisa
from PyQt6 import QtCore, QtWidgets, uic
from nanomol.instruments.visa_instrument import visa_instrument
from nanomol.utils.interactive_ui import interactive_ui

class keithley_2600(visa_instrument):
    """
    Keithley source-measure units (SMU) of the series 2600, 2600A and 2600B, for example models 2601, 2604B, 2612A and
    2612B.

    Each channel, 'a' or 'b', sources a voltage or a current, and measures both. Models with an odd last digit, like the
    2601, only have channel 'a'. The docstrings give the commands sent, as named in the reference manual (TSP commands),
    with X for the channel.

    Connecting turns all outputs off and resets the settings, see reset. Closing the connection turns all outputs off.
    If Python stops without closing it, the outputs stay as they are until the next connection.

    The Keithley doesn't reply to a command that it can't carry out, for example a voltage above the range: it stores an
    error and carries on with the old value. This driver asks for stored errors after every command and with every
    measurement, and raises them.

    One measurement at a time can use the Keithley, see reserve.
    """

    # without the maker, that not all write in the same way: firmware 4.0.5 has 'KEITHLEY INSTRUMENTS INC.,MODEL 2612B'
    id_reply_contains = 'Model 26'
    # limits set by reset, instead of those of the Keithley (1 A and 40 V in a 2604B), which could damage a sample
    default_current_limit = 1e-4   # A
    default_voltage_limit = 20     # V
    power_line_frequency = 50      # Hz
    # s, time that a point takes besides its wait and the measurement. Measured: 1.3 ms with a 2612B and 2.6 ms with a
    # 2604B by USB, 4.6 ms with a 2612A by GPIB, and 5.6 ms more with a 2601 by GPIB for the LED
    overhead_by_connection = {'USB': 0.003, 'GPIB': 0.006}

    # Function stored in the Keithley by initialise and used by measure_point. A point then takes one short command and
    # one reply. A channel without voltage is nil, which counts as false, and its readings are printed as nil.
    # smuX.nvbuffer1 and 2 are memories of the Keithley: overlappediv puts the current in the first and the voltage in
    # the second, and lets both channels measure at the same time.
    measure_point_function = """
        function measure_point(voltage_a, voltage_b, wait)
            if voltage_a then smua.source.levelv = voltage_a end
            if voltage_b then smub.source.levelv = voltage_b end
            delay(wait)
            if voltage_a then smua.measure.overlappediv(smua.nvbuffer1, smua.nvbuffer2) end
            if voltage_b then smub.measure.overlappediv(smub.nvbuffer1, smub.nvbuffer2) end
            waitcomplete()
            local i_a, v_a, limit_a, i_b, v_b, limit_b
            if voltage_a then
                i_a, v_a, limit_a = smua.nvbuffer1.readings[1], smua.nvbuffer2.readings[1], smua.source.compliance
            end
            if voltage_b then
                i_b, v_b, limit_b = smub.nvbuffer1.readings[1], smub.nvbuffer2.readings[1], smub.source.compliance
            end
            print(i_a, v_a, limit_a, i_b, v_b, limit_b, errorqueue.count)
        end"""

    # largest value of each range, to source or measure, by the third digit of the model number: '0' as in 2604B, '1' as in
    # 2612B. The other models have those of '1', and some of them also ranges below 100 nA
    voltage_ranges_by_model = {'0': [0.1, 1, 6, 40], '1': [0.2, 2, 20, 200]}      # V
    current_ranges_by_model = {'0': [1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 0.1, 1, 3],
                               '1': [1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 0.1, 1, 1.5]}      # A

    # what get_settings reads for each channel X. In TSP, "condition and x or y" is x if the condition is true, else y
    settings_read = {
        'source_function': 'smuX.source.func == smuX.OUTPUT_DCVOLTS and "voltage" or "current"',
        'voltage_source_range': 'smuX.source.autorangev == 1 and "auto" or smuX.source.rangev',
        'current_source_range': 'smuX.source.autorangei == 1 and "auto" or smuX.source.rangei',
        'current_limit': 'smuX.source.limiti',
        'voltage_limit': 'smuX.source.limitv',
        'voltage_measure_range': 'smuX.measure.autorangev == 1 and "auto" or smuX.measure.rangev',
        'current_measure_range': 'smuX.measure.autorangei == 1 and "auto" or smuX.measure.rangei',
        'lowest_current_measure_range': 'smuX.measure.lowrangei',    # used by the automatic range
        'nplc': 'smuX.measure.nplc' }

    def identify(self):
        """ Also stores the model, serial number, firmware and channels. """
        identity = super().identify()
        _, model, self.serial_number, self.firmware = [part.strip() for part in identity.split(',')]
        self.model = model.split()[-1]    # for example '2604B'
        self.channels = 'ab' if int(self.model[3]) % 2 == 0 else 'a'
        return identity

    def initialise(self):
        """ Called once connected and identified: outputs off and default settings, whatever was set before. """
        self.voltage_ranges = self.voltage_ranges_by_model['0' if self.model[2] == '0' else '1']
        self.current_ranges = self.current_ranges_by_model['0' if self.model[2] == '0' else '1']
        self.measure_point_overhead = self.overhead_by_connection['GPIB' if 'GPIB' in self.address.upper() else 'USB']
        self.used_by = None     # name of the measurement that is using the Keithley, see reserve
        self.signals = keithley_2600_signals()
        super().write('errorqueue.clear()')    # errors stored before connecting
        self.reset()
        # sent as one line, because the Keithley runs each line it receives on its own
        self.write(' '.join(self.measure_point_function.split()))

    def reset(self):
        """
        Turns all outputs off and resets all settings to default: 0 V, automatic ranges and nplc 1, as set by the
        Keithley, and the limits and the lowest current measure range of this driver. TSP: reset()
        """
        self.write('reset()')
        self.nplc = {ch: 1 for ch in self.channels}     # see measure_point_duration
        for ch in self.channels:
            self.set_current_limit(ch, self.default_current_limit)
            self.set_voltage_limit(ch, self.default_voltage_limit)
            self.set_current_measure_range(ch, 'auto')
        self.signals.nplc_changed.emit()

    # ---- use by measurements

    def reserve(self, measurement):
        """
        Reserves the Keithley for a measurement, until release is called. Raises an error if another one is using it.
        The window of the Keithley can't be used meanwhile. Commands are not blocked: every measurement has to call this.

        measurement : str
            name shown to the user, for example 'transfer'
        """
        with self.lock:
            if self.used_by is not None:
                raise RuntimeError('{} is in use by another measurement: {}'.format(self, self.used_by))
            self.used_by = measurement
        self.signals.used_by_changed.emit()

    def release(self):
        """ to call at the end of the measurement that called reserve """
        self.used_by = None
        self.signals.used_by_changed.emit()

    # ---- communication

    def write(self, command):
        """
        Sends a command, and raises an error if the Keithley could not carry it out.
        command : str
        """
        with self.lock:
            super().write(command)
            self.raise_errors(command)

    def query_values(self, query, duration=0):
        """
        Sends a query that prints several values, the last one errorqueue.count. Returns the others, as strings, or
        raises an error if the Keithley has stored one.

        query : str
        duration : float
            time in s that the Keithley needs before it can reply
        """
        with self.lock:
            *values, number_of_errors = self.query(query, duration).split('\t')
            if float(number_of_errors) > 0:
                self.raise_errors(query)
        return values

    def raise_errors(self, command):
        """
        Raises the errors stored in the Keithley, if any, and removes them from it. TSP: errorqueue
        command : str
            the last one sent, shown with the errors
        """
        errors = []
        with self.lock:
            while float(self.query('print(errorqueue.count)')) > 0:
                code, message = self.query('print(errorqueue.next())').split('\t')[:2]
                errors.append('{} (error {:.0f})'.format(message, float(code)))
        if errors:
            raise RuntimeError('{}: {}, after "{}"'.format(self, ', '.join(errors), command))

    # ---- source

    def source_voltage(self, ch, voltage):
        """
        Makes the channel a voltage source with this voltage. It is applied at once if the output is on.
        TSP: smuX.source.levelv, smuX.source.func

        ch : str
            channel, 'a' or 'b'
        voltage : float
            in V
        """
        self.set_source(ch, 'levelv', 'OUTPUT_DCVOLTS', voltage)

    def source_current(self, ch, current):
        """
        Makes the channel a current source with this current. It is applied at once if the output is on.
        TSP: smuX.source.leveli, smuX.source.func

        ch : str
            channel, 'a' or 'b'
        current : float
            in A
        """
        self.set_source(ch, 'leveli', 'OUTPUT_DCAMPS', current)

    def set_source(self, ch, level_name, function, level):
        """ used by source_voltage and source_current """
        # the level is set first, so that a channel that changes function while it is on doesn't apply an old level
        command = 'smuX.source.{0} = {1} if smuX.source.func ~= smuX.{2} then smuX.source.func = smuX.{2} end'
        self.write(command.format(level_name, level, function).replace('smuX', 'smu' + ch))

    def set_voltage_source_range(self, ch, voltage_range):
        """
        TSP: smuX.source.rangev, smuX.source.autorangev

        ch : str
            channel, 'a' or 'b'
        voltage_range : float or 'auto'
            largest voltage to source in V, the Keithley takes the smallest range that includes it. With 'auto' the
            range follows the voltage
        """
        self.set_range(ch, 'source', 'v', voltage_range)

    def set_current_source_range(self, ch, current_range):
        """
        TSP: smuX.source.rangei, smuX.source.autorangei

        ch : str
            channel, 'a' or 'b'
        current_range : float or 'auto'
            largest current to source in A, the Keithley takes the smallest range that includes it. With 'auto' the
            range follows the current
        """
        self.set_range(ch, 'source', 'i', current_range)

    def set_current_limit(self, ch, current):
        """
        Largest current, in either direction, that the channel lets through when it is a voltage source.
        TSP: smuX.source.limiti

        ch : str
            channel, 'a' or 'b'
        current : float
            in A
        """
        self.write('smu{}.source.limiti = {}'.format(ch, current))

    def set_voltage_limit(self, ch, voltage):
        """
        Largest voltage, of either sign, that the channel applies when it is a current source.
        TSP: smuX.source.limitv

        ch : str
            channel, 'a' or 'b'
        voltage : float
            in V
        """
        self.write('smu{}.source.limitv = {}'.format(ch, voltage))

    def output_on(self, channels):
        """
        TSP: smuX.source.output

        channels : str
            'a', 'b', or 'ab' for both at the same time
        """
        self.write(' '.join('smu{}.source.output = 1'.format(ch) for ch in channels))

    def output_off(self, channels=None):
        """
        TSP: smuX.source.output

        channels : str or None
            'a', 'b', or 'ab' for both at the same time. None: all channels
        """
        self.write(' '.join('smu{}.source.output = 0'.format(ch) for ch in channels or self.channels))

    # ---- measure

    def set_voltage_measure_range(self, ch, voltage_range):
        """
        Only has an effect on a channel that sources a current: a voltage source measures its voltage on the source
        range. TSP: smuX.measure.rangev, smuX.measure.autorangev

        ch : str
            channel, 'a' or 'b'
        voltage_range : float or 'auto'
            largest voltage to measure in V, the Keithley takes the smallest range that includes it. With 'auto' it
            finds the best range at each measurement
        """
        self.set_range(ch, 'measure', 'v', voltage_range)

    def set_current_measure_range(self, ch, current_range, lowest_range=1e-6):
        """
        Only has an effect on a channel that sources a voltage: a current source measures its current on the source
        range. TSP: smuX.measure.rangei, smuX.measure.autorangei, smuX.measure.lowrangei

        ch : str
            channel, 'a' or 'b'
        current_range : float or 'auto'
            largest current to measure in A, the Keithley takes the smallest range that includes it. With 'auto' it
            finds the best range at each measurement
        lowest_range : float
            smallest range in A that 'auto' may use. 1e-7 is more accurate below 100 nA, but needs a longer wait after
            each change of voltage, 50 ms or more
        """
        # in the A models and the 2601 it also limits a fixed range, although the manual says that only 'auto' uses it
        self.write('smu{}.measure.lowrangei = {}'.format(
            ch, lowest_range if current_range == 'auto' else min(lowest_range, current_range)))
        self.set_range(ch, 'measure', 'i', current_range)
        if current_range == 'auto':     # again: in the 2612A, from a range below the lowest, the first only raises it
            self.set_range(ch, 'measure', 'i', current_range)

    def set_range(self, ch, action, quantity, value):
        """
        Used by the four functions that set a range.

        action : str
            'source' or 'measure'
        quantity : str
            'v' or 'i'
        """
        if value == 'auto':
            self.write('smu{}.{}.autorange{} = 1'.format(ch, action, quantity))
        else:
            self.write('smu{}.{}.range{} = {}'.format(ch, action, quantity, value))   # also turns automatic range off

    def set_nplc(self, ch, nplc):
        """
        Duration of a measurement. TSP: smuX.measure.nplc

        ch : str
            channel, 'a' or 'b'
        nplc : float
            in power line cycles (20 ms at 50 Hz), from 0.001 to 25. Whole numbers cancel the noise of the power line
        """
        self.write('smu{}.measure.nplc = {}'.format(ch, nplc))
        self.nplc[ch] = nplc
        self.signals.nplc_changed.emit()

    def measure(self, ch):
        """
        Measures one channel as it is. TSP: smuX.measure.iv(), smuX.source.compliance

        ch : str
            channel, 'a' or 'b'

        Returns
        current : float
            in A, nan if above the range
        voltage : float
            in V, nan if above the range
        compliance : int
            1 if the current or voltage limit holds the source back, 0 if not. Not reliable for a current source of
            1 nA: channel a of a 2604B switched between 0 and 1 at its voltage limit. Right from 10 nA
        """
        return self.convert_reading(self.query_values(
            'local i, v = smu{0}.measure.iv() print(i, v, smu{0}.source.compliance, errorqueue.count)'.format(ch)))

    def start_measuring(self, ch, wait=0):
        """
        First half of measure. It doesn't wait for the reading, so that another Keithley can measure at the same time.
        finish_measuring returns the reading. TSP: smuX.measure.overlappediv, see measure_point_function

        ch : str
            channel, 'a' or 'b'
        wait : float
            time in s before measuring
        """
        # without asking for errors, which would take time: finish_measuring does it
        super().write('delay({1}) smu{0}.measure.overlappediv(smu{0}.nvbuffer1, smu{0}.nvbuffer2)'.format(ch, wait))

    def finish_measuring(self, ch):
        """
        To call after start_measuring. Waits until the reading is ready.

        ch : str
            channel, 'a' or 'b'

        Returns
        current, voltage, compliance : see measure
        """
        return self.convert_reading(self.query_values(
            'waitcomplete() print(smu{0}.nvbuffer1.readings[1], smu{0}.nvbuffer2.readings[1], '
            'smu{0}.source.compliance, errorqueue.count)'.format(ch)))

    def measure_point(self, voltages, wait=0.02):
        """
        Sets the voltage of one or both channels, waits, and measures these channels at the same time. The channels must
        be voltage sources, see source_voltage, with their output on.

        voltages : dict
            voltage in V of each channel, for example {'a': -10, 'b': 5}, or {'a': -10} to use channel 'a' alone
        wait : float
            time in s between setting the voltages and measuring. The Keithley itself needs 20 ms after a change of
            voltage to measure nA currents, and 100 ms below 10 nA or to compare the two directions of a sweep

        Returns
        readings : dict
            (current, voltage, compliance) of each channel in voltages, as returned by measure
        """
        values = self.query_values('measure_point({}, {}, {})'.format(
            voltages.get('a', 'nil'), voltages.get('b', 'nil'), wait), duration=wait)
        values_by_channel = {'a': values[:3], 'b': values[3:]}
        return {ch: self.convert_reading(values_by_channel[ch]) for ch in voltages}

    def measure_point_duration(self, wait):
        """
        wait : float
            see measure_point

        Returns
        duration : float
            shortest time in s from one measure_point to the next, for the channel with the largest nplc. A point takes
            longer when an automatic measure range changes
        """
        return wait + max(self.nplc.values()) / self.power_line_frequency + self.measure_point_overhead

    def convert_reading(self, values):
        """
        values : list of str
            current, voltage and compliance as printed by the Keithley

        Returns
        current, voltage, compliance : see measure
        """
        return self.number(values[0]), self.number(values[1]), int(values[2] == 'true')

    @staticmethod
    def number(text):
        """ reading as a float. The Keithley replies 9.91e37 if it is above the range, which becomes nan """
        value = float(text)
        return value if abs(value) < 9e37 else float('nan')

    def measure_resistance(self, ch):
        """
        Voltage divided by current, both measured, with the source as it is. TSP: smuX.measure.r()

        ch : str
            channel, 'a' or 'b'

        Returns
        resistance : float
            in ohm, nan if the current or the voltage is above the range
        """
        return self.number(self.query_values('print(smu{}.measure.r(), errorqueue.count)'.format(ch))[0])

    # ----

    def get_settings(self):
        """
        Settings read from the Keithley, to save them with a measurement.

        Returns
        settings : dict
            'model', 'serial_number', 'firmware', and the settings in settings_read for each channel, with the channel in
            front, for example 'a_source_function'. A range is 'auto' or a number. Units are V and A
        """
        settings = {'model': self.model, 'serial_number': self.serial_number, 'firmware': self.firmware}
        for ch in self.channels:
            query = 'print({}, errorqueue.count)'.format(', '.join(self.settings_read.values()))
            values = self.query_values(query.replace('smuX', 'smu' + ch))
            for name, value in zip(self.settings_read, values):
                is_text = value in ('voltage', 'current', 'auto')
                settings['{}_{}'.format(ch, name)] = value if is_text else float(value)
        return settings

    def get_state(self, ch):
        """
        What the channel is doing now.

        ch : str
            channel, 'a' or 'b'

        Returns
        state : dict
            'source_value' : float, in V or A
            'output_is_on' : bool
            'voltage_source_range', 'current_source_range', 'voltage_measure_range', 'current_measure_range' : float,
            the range in use in V or A, also if it is automatic. The Keithley chooses an automatic measure range when it
            measures
        """
        source_value, output, *ranges = [float(value) for value in self.query_values(
            'print(smuX.source.func == smuX.OUTPUT_DCVOLTS and smuX.source.levelv or smuX.source.leveli, '
            'smuX.source.output, smuX.source.rangev, smuX.source.rangei, smuX.measure.rangev, smuX.measure.rangei, '
            'errorqueue.count)'.replace('smuX', 'smu' + ch))]
        names = ('voltage_source_range', 'current_source_range', 'voltage_measure_range', 'current_measure_range')
        return {'source_value': source_value, 'output_is_on': output == 1, **dict(zip(names, ranges))}

    def close(self):
        """ Turns all outputs off and closes the connection. Does nothing if it is already closed. """
        try:
            self.output_off()
        except pyvisa.errors.InvalidSession:
            pass    # already closed
        finally:
            super().close()


def format_value(value, unit, number_format='{:#.5g}'):
    """ value with the prefix that suits it, for example -3.812e-9, 'A' -> '-3.8120 nA' """
    if math.isnan(value):
        return 'above range'
    prefixes = {-12: 'p', -9: 'n', -6: 'µ', -3: 'm', 0: '', 3: 'k', 6: 'M', 9: 'G'}
    exponent = 0 if value == 0 else 3 * math.floor(math.log10(abs(value)) / 3)
    exponent = min(max(exponent, min(prefixes)), max(prefixes))
    return (number_format + ' {}{}').format(value / 10**exponent, prefixes[exponent], unit)


class keithley_2600_signals(QtCore.QObject):
    """ Changes in the driver that windows show. Qt only allows signals in a QObject, which the driver is not. """
    used_by_changed = QtCore.pyqtSignal()
    nplc_changed = QtCore.pyqtSignal()


class keithley_2600_channel_ui(interactive_ui):
    """
    Part of the window of the Keithley for one channel: readings, source and settings.

    Widgets with the property shown_for, 'voltage' or 'current' in Qt Designer, only have an effect on a channel that
    sources this quantity, and are only shown then.

    keithley_ui : keithley_2600_ui
    ch : str
        channel, 'a' or 'b'
    """
    current_units = {'nA': 1e-9, 'µA': 1e-6, 'mA': 1e-3, 'A': 1}

    def __init__(self, keithley_ui, ch):
        super().__init__()
        self.keithley_ui = keithley_ui
        self.keithley = keithley_ui.keithley
        self.ch = ch
        self.is_showing_settings = False    # True while the widgets change to show the settings of the Keithley
        self.currents = {'source_current': 0, 'current_limit': 0}    # in A, whatever the unit shown
        uic.loadUi(os.path.join(os.path.dirname(__file__), 'keithley_2600_channel.ui'), self)
        self.channel_groupBox.setTitle('channel {}'.format(ch.upper()))
        self.setup_ranges()
        self.connect_widgets_by_name()

        self.voltage_radioButton.toggled.connect(lambda: self.send(self.change_source_function))
        self.source_voltage_doubleSpinBox.valueChanged.connect(lambda: self.send(self.send_source_value))
        self.source_current_doubleSpinBox.valueChanged.connect(lambda: self.send(self.send_source_value))
        self.source_current_unit_comboBox.currentTextChanged.connect(lambda: self.change_unit('source_current'))
        self.output_pushButton.clicked.connect(lambda is_on: self.send(self.switch_output, is_on))
        self.source_only_checkBox.toggled.connect(self.change_source_only)
        self.voltage_source_range_comboBox.currentTextChanged.connect(lambda: self.send(
            self.keithley.set_voltage_source_range, self.ch, self.voltage_ranges[self.voltage_source_range]))
        self.current_source_range_comboBox.currentTextChanged.connect(lambda: self.send(
            self.keithley.set_current_source_range, self.ch, self.current_ranges[self.current_source_range]))
        self.current_limit_doubleSpinBox.valueChanged.connect(lambda: self.send(
            self.keithley.set_current_limit, self.ch, self.current_limit * self.current_units[self.current_limit_unit]))
        self.current_limit_unit_comboBox.currentTextChanged.connect(lambda: self.change_unit('current_limit'))
        self.voltage_limit_doubleSpinBox.valueChanged.connect(lambda: self.send(
            self.keithley.set_voltage_limit, self.ch, self.voltage_limit))
        self.current_measure_range_comboBox.currentTextChanged.connect(lambda: self.send(
            self.keithley.set_current_measure_range, self.ch, *self.current_measure_ranges[self.current_measure_range]))
        self.voltage_measure_range_comboBox.currentTextChanged.connect(lambda: self.send(
            self.keithley.set_voltage_measure_range, self.ch, self.voltage_ranges[self.voltage_measure_range]))
        self.nplc_doubleSpinBox.valueChanged.connect(lambda: self.send(self.keithley.set_nplc, self.ch, self.nplc))

    def setup_ranges(self):
        """ fills the drop-down menus with the ranges of this model. Each dictionary is {text shown: value to send} """
        self.voltage_ranges = {self.range_text(value, 'V'): value for value in ['auto', *self.keithley.voltage_ranges]}
        self.current_ranges = {self.range_text(value, 'A'): value for value in ['auto', *self.keithley.current_ranges]}
        # arguments of set_current_measure_range: the range, and for auto also the lowest one
        self.current_measure_ranges = {self.range_text('auto', 'A', lowest): ('auto', lowest) for lowest in (1e-6, 1e-7)}
        self.current_measure_ranges.update(
            {self.range_text(value, 'A'): (value,) for value in self.keithley.current_ranges})
        self.voltage_source_range_comboBox.addItems(self.voltage_ranges)
        self.current_source_range_comboBox.addItems(self.current_ranges)
        self.current_measure_range_comboBox.addItems(self.current_measure_ranges)
        self.voltage_measure_range_comboBox.addItems(self.voltage_ranges)

    @staticmethod
    def range_text(value, unit, lowest=None):
        """ 1e-6 -> '1 µA', 'auto' -> 'auto', or 'auto, from 1 µA' if there is a lowest range """
        if value != 'auto':
            return format_value(value, unit, '{:g}')
        return 'auto' if lowest is None else 'auto, from {}'.format(format_value(lowest, unit, '{:g}'))

    # ---- from the window to the Keithley

    def send(self, action, *arguments):
        """ calls action, unless the widget only changed to show a setting of the Keithley """
        if not self.is_showing_settings:
            self.keithley_ui.run_action(action, *arguments)

    def send_source_value(self):
        if self.voltage_radioButton.isChecked():
            self.keithley.source_voltage(self.ch, self.source_voltage)
        else:
            self.keithley.source_current(self.ch, self.source_current * self.current_units[self.source_current_unit])

    def change_source_function(self):
        # off first: the value shown for the other function may be an old one
        self.keithley.output_off(self.ch)
        self.send_source_value()

    def switch_output(self, is_on):
        if is_on:
            # an experiment may have left another function or value: what is applied is what the window shows
            self.send_source_value()
            self.keithley.output_on(self.ch)
        else:
            self.keithley.output_off(self.ch)

    def change_unit(self, name):
        """ shows the same current in the new unit. name : 'source_current' or 'current_limit' """
        self.is_showing_settings = True
        self.show_current(name, self.currents[name])
        self.is_showing_settings = False

    def change_source_only(self):
        self.clear_reading()
        self.keithley_ui.continue_measuring()

    # ---- from the Keithley to the window

    def show_settings(self, settings, state):
        """
        settings : dict
            as returned by get_settings of the Keithley, without the channel in the names
        state : dict
            as returned by get_state of the Keithley
        """
        self.is_showing_settings = True
        source_function = settings['source_function']
        self.voltage_radioButton.setChecked(source_function == 'voltage')
        self.current_radioButton.setChecked(source_function == 'current')
        for widget in self.findChildren(QtWidgets.QWidget):
            if widget.property('shown_for') is not None:
                widget.setVisible(widget.property('shown_for') == source_function)
        if source_function == 'voltage':
            self.source_voltage_doubleSpinBox.setValue(state['source_value'])
        else:
            self.show_current('source_current', state['source_value'])
        self.output_pushButton.setChecked(state['output_is_on'])
        self.output_pushButton.setText('ON' if state['output_is_on'] else 'OFF')
        if not state['output_is_on']:
            self.clear_reading()
        self.voltage_source_range_comboBox.setCurrentText(self.range_text(settings['voltage_source_range'], 'V'))
        self.current_source_range_comboBox.setCurrentText(self.range_text(settings['current_source_range'], 'A'))
        self.show_current('current_limit', settings['current_limit'])
        self.voltage_limit_doubleSpinBox.setValue(settings['voltage_limit'])
        self.current_measure_range_comboBox.setCurrentText(self.range_text(
            settings['current_measure_range'], 'A', settings['lowest_current_measure_range']))
        self.voltage_measure_range_comboBox.setCurrentText(self.range_text(settings['voltage_measure_range'], 'V'))
        self.nplc_doubleSpinBox.setValue(settings['nplc'])
        self.nplc_duration_label.setText('{:g} ms'.format(settings['nplc'] / self.keithley.power_line_frequency * 1e3))
        self.show_ranges_in_use(state)
        self.is_showing_settings = False

    def show_current(self, name, current):
        """
        Shows a current in the unit chosen by the user.

        name : str
            'source_current' or 'current_limit'
        current : float
            in A
        """
        self.currents[name] = current
        value = current / self.current_units[getattr(self, name + '_unit')]
        spinbox = getattr(self, name + '_doubleSpinBox')
        spinbox.setDecimals(3 if math.isclose(round(value, 3), value, rel_tol=1e-5) else 6)   # e.g. 100 µA is 0.0001 A
        spinbox.setValue(value)

    def show_ranges_in_use(self, state):
        for name in ('voltage_source_range', 'current_source_range', 'voltage_measure_range', 'current_measure_range'):
            getattr(self, name + '_in_use_label').setText(self.range_text(state[name], 'V' if 'voltage' in name else 'A'))

    def is_to_measure(self):
        return self.output_pushButton.isChecked() and not self.source_only_checkBox.isChecked()

    def show_reading(self, current, voltage, compliance):
        """ see measure of the Keithley """
        if self.is_to_measure():    # not if it was turned off during the measurement
            self.measured_current_lineEdit.setText(format_value(current, 'A'))
            self.measured_voltage_lineEdit.setText(format_value(voltage, 'V'))
            self.compliance_lineEdit.setText('yes' if compliance else 'no')
            self.show_ranges_in_use(self.keithley.get_state(self.ch))

    def clear_reading(self):
        for line_edit in (self.measured_current_lineEdit, self.measured_voltage_lineEdit, self.compliance_lineEdit):
            line_edit.clear()


class keithley_2600_ui(interactive_ui):
    """
    Window to use a Keithley 2600 by hand, like its front panel: source, readings and settings of each channel.

    A change is sent at once, and the window then shows the settings read back from the Keithley: the old ones, if it
    refused the change. Errors are shown in the window. Opening the window changes nothing in the Keithley. Closing it
    turns the outputs off that it shows as ON.

    The window can't be used while a measurement uses the Keithley. It is not updated either, so that it doesn't slow
    the measurement down: it shows the settings again at the end.

    keithley : keithley_2600
    """
    measured = QtCore.pyqtSignal(dict, str)     # reading of each channel, error message

    def __init__(self, keithley):
        super().__init__()
        self.keithley = keithley
        self.is_measuring = False
        uic.loadUi(os.path.join(os.path.dirname(__file__), 'keithley_2600.ui'), self)
        self.setWindowTitle('Keithley {}'.format(keithley.model))
        self.resistance_channel_comboBox.addItems([ch.upper() for ch in keithley.channels])
        self.connect_widgets_by_name()
        self.channel_uis = {ch: keithley_2600_channel_ui(self, ch) for ch in keithley.channels}
        for channel_ui in self.channel_uis.values():
            self.channels_horizontalLayout.addWidget(channel_ui)
        self.measure_once_pushButton.clicked.connect(self.measure_once)
        self.measure_continuously_pushButton.toggled.connect(self.continue_measuring)
        self.reset_pushButton.clicked.connect(lambda: self.run_action(self.keithley.reset))
        self.outputs_off_pushButton.clicked.connect(lambda: self.run_action(self.keithley.output_off))
        self.measure_resistance_pushButton.clicked.connect(self.measure_resistance)
        self.measured.connect(self.show_readings)
        self.keithley.signals.used_by_changed.connect(self.show_usage)
        self.show_usage()

    def run_action(self, action, *arguments):
        """ Calls action(*arguments), shows its error in the window if it raises one, then shows the settings """
        try:
            try:
                action(*arguments)
            finally:
                self.show_settings()
            self.show_message('')
        except Exception as error:
            self.show_message(str(error))
        self.continue_measuring()

    def show_settings(self):
        """ shows the settings that the Keithley has now """
        settings = self.keithley.get_settings()
        for ch, channel_ui in self.channel_uis.items():
            channel_settings = {name[2:]: value for name, value in settings.items() if name.startswith(ch + '_')}
            channel_ui.show_settings(channel_settings, self.keithley.get_state(ch))

    def show_usage(self):
        """ freezes the window while a measurement uses the Keithley, and shows which one """
        # what counts is used_by now: when this runs, the next measurement may already have started
        used_by = self.keithley.used_by
        identity = 'Keithley {0.model}, serial number {0.serial_number}, firmware {0.firmware}'.format(self.keithley)
        self.identity_label.setText(identity if used_by is None else '{}, in use by: {}'.format(identity, used_by))
        if used_by is None:
            self.run_action(self.controls_widget.setEnabled, True)      # also shows the settings
        else:
            self.measure_continuously_pushButton.setChecked(False)
            self.controls_widget.setEnabled(False)
            for channel_ui in self.channel_uis.values():
                channel_ui.output_pushButton.setText('in use')      # not OFF, while the measurement turns it on

    # ---- measure

    def measure_once(self):
        if not any(channel_ui.is_to_measure() for channel_ui in self.channel_uis.values()):
            self.show_message('Nothing to measure: turn an output on first.')
        self.measure()

    def continue_measuring(self):
        """ measures if "measure continuously" is pressed, see show_readings """
        if self.measure_continuously_pushButton.isChecked():
            self.measure()

    def measure(self):
        """ Measures the channels that are on, once, and shows the readings when they arrive, see show_readings """
        channels = [ch for ch, channel_ui in self.channel_uis.items() if channel_ui.is_to_measure()]
        if channels and not self.is_measuring:
            self.is_measuring = True
            # in a thread, so that the window keeps responding: a reading can take seconds with a high nplc
            threading.Thread(target=self.take_readings, args=(channels,)).start()

    def take_readings(self, channels):
        readings, message = {}, ''
        try:
            for ch in channels:
                readings[ch] = self.keithley.measure(ch)
        except Exception as error:
            message = str(error)
        self.measured.emit(readings, message)

    def show_readings(self, readings, message):
        """ Shows the readings, or the error. While measuring continuously, this starts the next measurement. """
        self.is_measuring = False
        try:
            for ch, reading in readings.items():
                self.channel_uis[ch].show_reading(*reading)
        except Exception as error:
            message = message or str(error)
        if message:
            self.measure_continuously_pushButton.setChecked(False)
            self.show_message(message)
        self.continue_measuring()

    def measure_resistance(self):
        self.resistance_lineEdit.clear()
        ch = self.resistance_channel.lower()
        if not self.channel_uis[ch].output_pushButton.isChecked():
            self.show_message('Turn the output of channel {} on first.'.format(self.resistance_channel))
            return
        try:
            self.resistance_lineEdit.setText(format_value(self.keithley.measure_resistance(ch), 'Ω'))
            self.show_message('')
        except Exception as error:
            self.show_message(str(error))

    # ----

    def changeEvent(self, event):
        """ stops measuring when the window is disabled, as the experiment planner does while it runs """
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.Type.EnabledChange and not self.isEnabled():
            self.measure_continuously_pushButton.setChecked(False)

    def closeEvent(self, event):
        self.measure_continuously_pushButton.setChecked(False)
        channels_on = [ch for ch, channel_ui in self.channel_uis.items() if channel_ui.output_pushButton.isChecked()]
        if channels_on and self.keithley.used_by is None:
            self.run_action(self.keithley.output_off, channels_on)
        event.accept()


if __name__ == '__main__' :
    
    myKeithley = keithley_2600(address = 'GPIB0::27::INSTR')
    #myKeithley = keithley_2600(address = 'USB0::0x05E6::0x2604::4101847::INSTR')
    
    ui_app = QtWidgets.QApplication([])
    ui = keithley_2600_ui(myKeithley)
    ui.show()
    ui_app.exec()
