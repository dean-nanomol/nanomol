# -*- coding: utf-8 -*-
"""
Created on Wed Aug 16 14:47:39 2023

@author: deankos
"""

import os
import pyvisa
from PyQt6 import QtWidgets, uic
from nanomol.instruments.visa_instrument import visa_instrument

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
    """

    id_reply_contains = 'Keithley Instruments Inc., Model 26'
    # limits set by reset, instead of those of the Keithley (1 A and 40 V in a 2604B), which could damage a sample
    default_current_limit = 1e-4   # A
    default_voltage_limit = 20     # V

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

    def initialise(self):
        """ Called once connected and identified: outputs off and default settings, whatever was set before. """
        _, model, self.serial_number, self.firmware = [part.strip() for part in self.identity.split(',')]
        self.model = model.split()[-1]    # for example '2604B'
        self.channels = 'ab' if int(self.model[3]) % 2 == 0 else 'a'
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
        for ch in self.channels:
            self.set_current_limit(ch, self.default_current_limit)
            self.set_voltage_limit(ch, self.default_voltage_limit)
            self.set_current_measure_range(ch, 'auto')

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
        if current_range == 'auto':
            self.write('smu{}.measure.lowrangei = {}'.format(ch, lowest_range))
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

    def convert_reading(self, values):
        """
        values : list of str
            current, voltage and compliance as printed by the Keithley

        Returns
        current, voltage, compliance : see measure
        """
        current, voltage = [float(value) for value in values[:2]]
        # the Keithley replies 9.91e37 if the value is above the range
        current, voltage = [value if abs(value) < 9e37 else float('nan') for value in (current, voltage)]
        return current, voltage, int(values[2] == 'true')

    def measure_resistance(self, ch):
        """
        Voltage divided by current, both measured, with the source as it is. TSP: smuX.measure.r()

        ch : str
            channel, 'a' or 'b'

        Returns
        resistance : float
            in ohm
        """
        return float(self.query_values('print(smu{}.measure.r(), errorqueue.count)'.format(ch))[0])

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

    def close(self):
        """ Turns all outputs off and closes the connection. Does nothing if it is already closed. """
        try:
            self.output_off()
        except pyvisa.errors.InvalidSession:
            pass    # already closed
        finally:
            super().close()


class keithley_2600_ui(QtWidgets.QWidget):
    """
    User interface for basic settings of Keithley 2600 instruments.
    """
    
    def __init__(self, keithley):
        super().__init__()
        self.keithley = keithley
        ui_file_path = os.path.join(os.path.dirname(__file__), 'keithley_2600.ui')
        uic.loadUi(ui_file_path, self)
        self.V_source_range_a_comboBox.currentTextChanged.connect(self.update_setting)
        self.V_source_limit_a_doubleSpinBox.valueChanged.connect(self.update_setting)
        self.V_measure_range_a_comboBox.currentTextChanged.connect(self.update_setting)
        self.I_source_range_a_comboBox.currentTextChanged.connect(self.update_setting)
        self.I_source_limit_a_doubleSpinBox.valueChanged.connect(self.update_setting)
        self.I_measure_range_a_comboBox.currentTextChanged.connect(self.update_setting)
        self.nplc_a_doubleSpinBox.valueChanged.connect(self.update_setting)
        self.V_source_range_b_comboBox.currentTextChanged.connect(self.update_setting)
        self.V_source_limit_b_doubleSpinBox.valueChanged.connect(self.update_setting)
        self.V_measure_range_b_comboBox.currentTextChanged.connect(self.update_setting)
        self.I_source_range_b_comboBox.currentTextChanged.connect(self.update_setting)
        self.I_source_limit_b_doubleSpinBox.valueChanged.connect(self.update_setting)
        self.I_measure_range_b_comboBox.currentTextChanged.connect(self.update_setting)
        self.nplc_b_doubleSpinBox.valueChanged.connect(self.update_setting)
        self.update_all_settings()
        
    def update_setting(self, calling_widget=None):
        """
        Check which widget emitted the signal and update the corresponding keithley setting.
        If calling method directly pass calling_widget.
        """
        if isinstance(calling_widget, QtWidgets.QWidget):
            # called directly, e.g. by update_all_settings. self.sender() cannot be used then: PyQt returns the
            # sender of the signal that started the code running now, e.g. a timer of the experiment planner
            sender = calling_widget
        else:
            # called by a widget signal. calling_widget then holds the new value sent by the signal
            sender = self.sender()
        if sender == self.V_source_range_a_comboBox:
            self.keithley.set_voltage_source_range('a', float(sender.currentText()))
        elif sender == self.V_source_limit_a_doubleSpinBox:
            self.keithley.set_voltage_limit('a', sender.value())
        elif sender == self.V_measure_range_a_comboBox:
            self.keithley.set_voltage_measure_range('a', float(sender.currentText()))
        elif sender == self.I_source_range_a_comboBox:
            self.keithley.set_current_source_range('a', float(sender.currentText()))
        elif sender == self.I_source_limit_a_doubleSpinBox:
            self.keithley.set_current_limit('a', sender.value())
        elif sender == self.I_measure_range_a_comboBox:
            self.keithley.set_current_measure_range('a', float(sender.currentText()))
        elif sender == self.nplc_a_doubleSpinBox:
            self.keithley.set_nplc('a', sender.value())
        elif sender == self.V_source_range_b_comboBox:
            self.keithley.set_voltage_source_range('b', float(sender.currentText()))
        elif sender == self.V_source_limit_b_doubleSpinBox:
            self.keithley.set_voltage_limit('b', sender.value())
        elif sender == self.V_measure_range_b_comboBox:
            self.keithley.set_voltage_measure_range('b', float(sender.currentText()))
        elif sender == self.I_source_range_b_comboBox:
            self.keithley.set_current_source_range('b', float(sender.currentText()))
        elif sender == self.I_source_limit_b_doubleSpinBox:
            self.keithley.set_current_limit('b', sender.value())
        elif sender == self.I_measure_range_b_comboBox:
            self.keithley.set_current_measure_range('b', float(sender.currentText()))
        elif sender == self.nplc_b_doubleSpinBox:
            self.keithley.set_nplc('b', sender.value())
            
    def update_all_settings(self):
        """
        Read current state of all ui items and update keithley settings.
        """
        widgets = []
        widget_types = [QtWidgets.QDoubleSpinBox, QtWidgets.QComboBox]
        for widget_type in widget_types:
            widgets.extend(self.findChildren(widget_type))
        for widget in widgets:
            ch = widget.objectName().rsplit('_', 2)[1]    # for example nplc_a_doubleSpinBox
            if ch in self.keithley.channels:    # models like the 2601 have no channel b
                self.update_setting(calling_widget=widget)
    
if __name__ == '__main__' :
    
    myKeithley = keithley_2600(address = 'GPIB0::27::INSTR')
    #myKeithley = keithley_2600(address = 'USB0::0x05E6::0x2604::4101847::INSTR')
    
    ui_app = QtWidgets.QApplication([])
    ui = keithley_2600_ui(myKeithley)
    ui.show()
    ui_app.exec()
