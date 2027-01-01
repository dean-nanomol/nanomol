# -*- coding: utf-8 -*-
"""
Created on Wed Dec 13 12:39:43 2023

@author: deankos
"""

import os
from PyQt6 import QtCore, QtWidgets, uic
from nanomol.instruments.keithley_2600 import keithley_2600, format_value
from nanomol.utils.interactive_ui import interactive_ui


class keithley_2600_LED_driver_ui(interactive_ui):
    """
    Window to drive an LED with a Keithley 2600, at constant current or constant voltage. The light is off, on or in
    pulses. A change is sent at once, and the LED is measured after it. After an error the light is turned off.

    Experiments can switch and measure the LED at their own points, so that it lines up in time with their data, see
    recorded_instruments in transistor_experiment. During a measurement only the light, the constant current and the
    constant voltage can be changed, and the next point applies the change. The light stays as it is set here before and
    after a measurement. Closing the window turns it off.
    """

    channel = 'a'
    smallest_current_range = 1e-3       # A, of those offered in the window
    default_current_range = 0.1         # A
    default_voltage_range = 6           # V. In models without this range, the next one
    changeable_settings = ('light', 'constant_current_mA', 'constant_voltage')      # during a measurement

    measured = QtCore.pyqtSignal(float, float, int)     # current, voltage, compliance, see measure of the Keithley

    def __init__(self, smu):
        """
        smu : keithley_2600
            connected to the LED, and to nothing else
        """
        super().__init__()
        self.smu = smu
        self.output = 0                     # 1 while the light is on, 0 while it is off, also in pulses
        self.source_has_changed = False     # True until the new constant current or voltage is sent
        self.first_pulse_time = None        # s, time of the point in which the pulses of a measurement started
        uic.loadUi(os.path.join(os.path.dirname(__file__), 'keithley_2600_LED_driver.ui'), self)
        self.setWindowTitle('LED (Keithley {} {})'.format(smu.model, smu.serial_number))
        self.current_ranges = {format_value(value, 'A', '{:g}'): value for value in smu.current_ranges
                               if value >= self.smallest_current_range}
        self.voltage_ranges = {format_value(value, 'V', '{:g}'): value for value in smu.voltage_ranges}
        for combobox, ranges, default in (
                (self.current_range_comboBox, self.current_ranges, self.default_current_range),
                (self.voltage_range_comboBox, self.voltage_ranges, self.default_voltage_range)):
            combobox.addItems(ranges)
            combobox.setCurrentText(next(text for text, value in ranges.items() if value >= default))
        self.connect_widgets_by_name()

        self.pulse_timer = QtCore.QTimer(self, singleShot=True, timerType=QtCore.Qt.TimerType.PreciseTimer)
        self.pulse_timer.timeout.connect(lambda: self.run_action(self.switch, 1 - self.output))
        for radiobutton in self.light_groupBox.findChildren(QtWidgets.QRadioButton):
            radiobutton.toggled.connect(lambda is_checked: is_checked and self.run_action(self.change_light))
        for radiobutton in self.source_groupBox.findChildren(QtWidgets.QRadioButton):
            radiobutton.toggled.connect(lambda is_checked: is_checked and self.change_source())
        for spinbox in (self.constant_current_mA_doubleSpinBox, self.constant_voltage_doubleSpinBox):
            spinbox.valueChanged.connect(self.change_source)
        for setting_changed, action in (
                (self.current_limit_mA_doubleSpinBox.valueChanged, self.send_current_limit),
                (self.voltage_limit_doubleSpinBox.valueChanged, self.send_voltage_limit),
                (self.current_range_comboBox.currentTextChanged, self.send_current_range),
                (self.voltage_range_comboBox.currentTextChanged, self.send_voltage_range)):
            setting_changed.connect(lambda _, action=action: self.run_action(action))
        self.measure_pushButton.clicked.connect(lambda: self.run_action())
        self.measured.connect(self.show_reading)
        self.smu.signals.used_by_changed.connect(self.show_usage)
        self.run_action(self.send_settings)

    def run_action(self, action=None, *arguments):
        """
        Calls action(*arguments), if any, and measures the LED. After an error, turns the light off and shows the error
        in the window. Does nothing while a measurement uses the LED: only the measurement sends commands then.
        """
        with self.smu.lock:     # so that no measurement can start meanwhile
            if self.smu.used_by is not None:
                return
            try:
                if action is not None:
                    action(*arguments)
                self.show_reading(*(self.smu.measure(self.channel) if self.output else (0, 0, 0)))
            except Exception as error:
                message = str(error)
                if self.light != 'off':
                    self.light_off_radioButton.setChecked(True)     # turns it off, and shows an error if it can't
                    message = '\n'.join([message, self.message_label.text()]).strip()
                elif self.output:
                    message += '\nThe LED may still be on.'
                self.show_message(message)

    def show_reading(self, current, voltage, compliance):
        """ see measure of the Keithley. Shows nothing while the light is off """
        current_text, voltage_text = '', ''
        if self.output:
            current_text, voltage_text = format_value(current, 'A'), format_value(voltage, 'V')
            if compliance and self.source == 'constant_current':
                voltage_text += ', at its limit'
            elif compliance:
                current_text += ', at its limit'
        self.measured_current_label.setText(current_text)
        self.measured_voltage_label.setText(voltage_text)
        self.show_message('')

    def show_usage(self):
        """ locks what can't be changed during a measurement. After it, continues with the light set in the window """
        is_free = self.smu.used_by is None
        for widget, name in self.connected_widgets.items():
            if name not in self.changeable_settings:
                widget.setEnabled(is_free)
        self.measure_pushButton.setEnabled(is_free)
        self.run_action(self.change_light)

    # ---- settings

    def send_settings(self):
        for send in (self.send_current_range, self.send_voltage_range, self.send_current_limit,
                     self.send_voltage_limit, self.send_source):
            send()

    def send_current_limit(self):
        """ only has an effect at constant voltage """
        self.smu.set_current_limit(self.channel, self.current_limit_mA / 1000)

    def send_voltage_limit(self):
        """ only has an effect at constant current """
        self.smu.set_voltage_limit(self.channel, self.voltage_limit)

    def send_current_range(self):
        """ to source and to measure. The constant current can't be above it """
        current_range = self.current_ranges[self.current_range]
        # first, because the Keithley refuses a range below the current that it has
        self.constant_current_mA_doubleSpinBox.setMaximum(current_range * 1000)
        self.smu.set_current_source_range(self.channel, current_range)
        self.smu.set_current_measure_range(self.channel, current_range)

    def send_voltage_range(self):
        """ to source and to measure. The constant voltage can't be above it """
        voltage_range = self.voltage_ranges[self.voltage_range]
        self.constant_voltage_doubleSpinBox.setRange(-voltage_range, voltage_range)
        self.smu.set_voltage_source_range(self.channel, voltage_range)
        self.smu.set_voltage_measure_range(self.channel, voltage_range)

    def change_source(self):
        self.source_has_changed = True
        self.run_action(self.send_source)

    def send_source(self):
        """ the constant current or the constant voltage, whichever is selected """
        self.source_has_changed = False     # first, so that a change during the next lines is not lost
        if self.source == 'constant_current':
            self.smu.source_current(self.channel, self.constant_current_mA / 1000)
        else:
            self.smu.source_voltage(self.channel, self.constant_voltage)

    def get_settings(self):
        """ to save them with a measurement """
        return {**super().get_settings(), 'keithley_model': self.smu.model,
                'keithley_serial_number': self.smu.serial_number}

    # ---- light

    def change_light(self):
        """ off, on, or the start of the pulses """
        self.pulse_timer.stop()
        if self.source_has_changed:     # during a measurement, after its last point
            self.send_source()
        self.switch(int(self.light != 'off'))

    def switch(self, output):
        """ output : 1 for on, 0 for off. In pulses, it is switched again after the time set in the window """
        self.set_output(output)
        if self.light == 'pulses':
            self.pulse_timer.start(round(1000 * (self.pulse_on_time if output else self.pulse_off_time)))

    def set_output(self, output):
        """ output : 1 for on, 0 for off """
        if output and not self.output:
            self.output = 1     # first: after an error the light may be on
            self.smu.output_on(self.channel)
        elif self.output and not output:
            self.smu.output_off(self.channel)
            self.output = 0

    # ---- called by a measurement that uses the LED, in its thread

    def get_pulse_times(self, time_per_point):
        """
        Pulses are switched at the start of a point, so they last whole points.

        time_per_point : float
            in s, 0 if the points follow each other as fast as possible

        Returns
        on_time, off_time : float
            in s, the times set in the window rounded to whole points
        """
        times = (self.pulse_on_time, self.pulse_off_time)
        if time_per_point > 0:
            times = tuple(max(round(duration / time_per_point), 1) * time_per_point for duration in times)
        return times

    def stop_pulses(self):
        """ to call before the points of a measurement or of a curve: the first pulse starts with the first point """
        self.first_pulse_time = None
        if self.light == 'pulses':
            self.set_output(0)

    def start_point(self, point_time, time_per_point, wait):
        """
        Applies the changes made in the window, switches the light if it is time for it, and starts to measure the LED.
        finish_point returns the reading.

        point_time : float
            planned time of the point in s, or the real one if the points follow each other as fast as possible
        time_per_point : float
            see get_pulse_times
        wait : float
            time in s before measuring
        """
        light = self.light      # read only once, as it can be changed at any moment
        output = int(light == 'on')
        if light != 'pulses':
            self.first_pulse_time = None
        else:
            if self.first_pulse_time is None:
                self.first_pulse_time = point_time
            on_time, off_time = self.get_pulse_times(time_per_point)
            # in the middle of the point, so that rounding errors don't change it
            output = int((point_time - self.first_pulse_time + time_per_point / 2) % (on_time + off_time) < on_time)
        self.reading_is_shown = self.source_has_changed or output != self.output
        if self.source_has_changed:
            self.send_source()
        self.set_output(output)
        self.smu.start_measuring(self.channel, wait)

    def finish_point(self):
        """
        Returns
        output : int
            1 if the light was on, 0 if it was off
        current, voltage, compliance : see measure of the Keithley
        """
        reading = self.smu.finish_measuring(self.channel)
        if self.reading_is_shown:       # only after a change, not in every point
            self.measured.emit(*reading)
        return self.output, *reading

    # ----

    def closeEvent(self, event):
        self.light_off_radioButton.setChecked(True)
        event.accept()


if __name__ == '__main__' :

    myKeithley = keithley_2600(address = 'GPIB0::26::INSTR')

    ui_app = QtWidgets.QApplication([])
    ui = keithley_2600_LED_driver_ui(myKeithley)
    ui.show()
    ui_app.exec()
