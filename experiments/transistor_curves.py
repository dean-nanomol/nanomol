# -*- coding: utf-8 -*-
"""
Created on Wed Dec 23 17:08:40 2026

@author: deankos
"""

import collections
import time
import numpy as np
from nanomol.experiments.experiment import experiment
from nanomol.utils.live_plot import live_plot


class transistor_curves(experiment):
    """
    What transfer and output curves have in common: two voltage loops, the plots and the saved data.
    "curve" refers to the inner loop: one voltage changes point by point, and the currents are plotted against it.
    "sweep" refers to the outer loop: the other voltage is constant during a curve, and changes between curves.
    A subclass says which voltage is which, with sweep_label and curve_label: 'DS' or 'GS'.
    """

    sweep_label = None
    curve_label = None

    def __init__(self, smu, datafile):
        """
        smu : keithley_2600
        datafile : hdf5_datafile
        """
        super().__init__(smu, datafile)
        voltage_label = 'V_{} [V]'.format(self.curve_label)
        self.live_plot = live_plot([(voltage_label, 'I_{} [A]'.format(self.curve_label)),
                                    (voltage_label, 'I_{} [A]'.format(self.sweep_label))])
        self.plot_layout.addWidget(self.live_plot)
        self.curve_is_unsaved = False           # True from the start of a curve until it is saved
        self.channels_with_auto_range = []      # see prepare()
        for changed in (self.time_per_point_doubleSpinBox.valueChanged, self.wait_before_reading_doubleSpinBox.valueChanged,
                        self.smu.signals.nplc_changed):
            changed.connect(self.show_minimum_time_per_point)
        self.show_minimum_time_per_point()

    def show_minimum_time_per_point(self):
        """ in red if time_per_point is below it: the measurement then takes the minimum """
        minimum = round(self.smu.measure_point_duration(self.wait_before_reading), 3)
        self.minimum_time_per_point_label.setText('minimum time per point: {:.3f} s'.format(minimum))
        is_too_short = 0 < self.time_per_point < minimum
        self.minimum_time_per_point_label.setStyleSheet('color: red' if is_too_short else '')

    def setting_problems(self):
        problems = self.smu_problems([
            (getattr(self, label + '_channel'), {name: getattr(self, name) for name in ('V_{}_min'.format(label),
                                                                                       'V_{}_max'.format(label))})
            for label in ('DS', 'GS')])
        for label in ('DS', 'GS'):
            if getattr(self, 'V_{}_min'.format(label)) > getattr(self, 'V_{}_max'.format(label)):
                problems.append('V_{0}_min is above V_{0}_max.'.format(label))
        return problems

    def prepare(self):
        self.sweep_channel = getattr(self, self.sweep_label + '_channel')
        self.curve_channel = getattr(self, self.curve_label + '_channel')
        self.channels_in_use = [self.sweep_channel, self.curve_channel]
        self.sweep_voltages = self.get_voltages(self.sweep_label, self.sweep_direction, self.sweep_mode)
        self.curve_voltages = self.get_voltages(self.curve_label, self.curve_direction, self.curve_mode)
        settings = self.smu.get_settings()
        for ch, voltages in ((self.sweep_channel, self.sweep_voltages), (self.curve_channel, self.curve_voltages)):
            # the first voltage goes first: the Keithley refuses a range below the voltage that it has
            self.smu.source_voltage(ch, voltages[0])
            if settings[ch + '_voltage_source_range'] == 'auto':
                # the smallest range for all voltages, so that it doesn't change in the middle of a curve
                self.smu.set_voltage_source_range(ch, np.abs(voltages).max())
                self.channels_with_auto_range.append(ch)

    def turn_outputs_off(self, error):
        super().turn_outputs_off(error)
        for ch in self.channels_with_auto_range:
            self.smu.set_voltage_source_range(ch, 'auto')
        self.channels_with_auto_range = []

    def measure(self):
        number_of_curves = self.sweep_voltages.size * self.N_measurements
        self.live_plot.clear(number_of_curves=number_of_curves)
        self.point_duration = max(self.time_per_point, self.smu.measure_point_duration(self.wait_before_reading))
        self.curve_duration = self.wait_before_first_point + self.curve_voltages.size * self.point_duration
        self.labels_at_current_limit = set()
        self.curves_left = number_of_curves
        self.set_remaining_time(self.curve_duration + self.get_time_after_curve())
        for measurement_counter in range(self.N_measurements):
            for sweep_voltage in self.sweep_voltages:
                self.measure_curve(sweep_voltage, measurement_counter)
                self.curves_left -= 1
                if self.curves_left > 0:
                    self.wait_until(time.perf_counter() + self.delay_between_curves)
                if not self.measurement_is_running:
                    return

    def get_voltages(self, label, direction, mode):
        """
        label : str
            'DS' or 'GS'
        direction : str
            'positive' or 'negative'
        mode : str
            'one_way' or 'loop'

        Returns
        voltages : numpy array
            all voltages of one loop, in the order in which they are applied. If the step doesn't fit a whole number of
            times between minimum and maximum, they end before the maximum
        """
        minimum, maximum, step = [getattr(self, 'V_{}_{}'.format(label, name)) for name in ('min', 'max', 'step')]
        number_of_steps = int((maximum - minimum) / step + 1e-6)    # 1e-6: 0.3 / 0.1 is 2.9999999999999996
        voltages = minimum + step * np.arange(number_of_steps + 1)
        if direction == 'negative':
            voltages = np.flip(voltages)
        if mode == 'loop':
            voltages = np.append(voltages, np.flip(voltages))
        return voltages

    def get_time_after_curve(self):
        """ returns the time in s that the measurement needs after the present curve """
        return (self.curves_left - 1) * (self.delay_between_curves + self.curve_duration)

    def measure_curve(self, sweep_voltage, measurement_counter):
        """
        Measures and saves one curve, or its first points if the measurement is stopped. Both outputs are only on during
        the curve.

        sweep_voltage : float
            constant voltage of this curve
        measurement_counter : int
            how many times all curves were measured before
        """
        voltages = {self.sweep_channel: sweep_voltage, self.curve_channel: self.curve_voltages[0]}
        for ch, voltage in voltages.items():
            self.smu.source_voltage(ch, voltage)
        self.smu.output_on(self.channels_in_use)
        self.wait_until(time.perf_counter() + self.wait_before_first_point)
        if not self.measurement_is_running:
            return      # no points to save. The outputs are turned off at the end of the measurement
        self.create_curve_group(sweep_voltage, measurement_counter)
        self.data = collections.defaultdict(list)       # dataset name : one value for each point
        self.curve_is_unsaved = True
        self.live_plot.new_curve('V_{}={:g}'.format(self.sweep_label, sweep_voltage))
        start_time = time.perf_counter()
        for point_number, curve_voltage in enumerate(self.curve_voltages):
            # all points follow the clock of the curve: after a slow one, the next ones catch up
            self.wait_until(start_time + point_number * self.time_per_point)
            if not self.measurement_is_running:
                break
            voltages[self.curve_channel] = curve_voltage
            readings = self.smu.measure_point(voltages, self.wait_before_reading)
            self.data['time'].append(time.perf_counter() - start_time)
            for label, ch in ((self.sweep_label, self.sweep_channel), (self.curve_label, self.curve_channel)):
                measured_current, measured_voltage, compliance = readings[ch]
                self.data['measured_I_' + label].append(measured_current)
                self.data['measured_V_' + label].append(measured_voltage)
                self.data['calculated_V_' + label].append(voltages[ch])
                self.data['compliance_V_' + label].append(compliance)
                if compliance and label not in self.labels_at_current_limit:
                    self.labels_at_current_limit.add(label)
                    self.add_warning('I_{} reached the current limit, first at V_{} = {:g} V, V_{} = {:g} V.'.format(
                        label, self.sweep_label, sweep_voltage, self.curve_label, curve_voltage))
            sweep_current, curve_current = readings[self.sweep_channel][0], readings[self.curve_channel][0]
            measured_curve_voltage = readings[self.curve_channel][1]
            self.live_plot.new_point((measured_curve_voltage, curve_current), (measured_curve_voltage, sweep_current))
            points_left = self.curve_voltages.size - point_number - 1
            self.set_remaining_time(points_left * self.point_duration + self.get_time_after_curve())
        self.smu.output_off(self.channels_in_use)
        self.save_curve()

    def create_curve_group(self, sweep_voltage, measurement_counter):
        """ creates curve_group, the group of one curve in data_group. For the arguments see measure_curve() """
        name = self.datafile.get_unique_group_name(self.data_group, basename='curve', max_N=10000)
        self.curve_group = self.data_group.create_group(name)
        self.curve_group.attrs.create('timestamp', self.datafile.timestamp())
        self.curve_group.attrs.create('V_' + self.sweep_label, sweep_voltage)
        self.curve_group.attrs.create('measurement_counter', measurement_counter)

    def save_curve(self):
        # set before saving, so that save_remaining_data() does not try again if saving fails
        self.curve_is_unsaved = False
        if not self.data:
            return
        self.data['time'] = np.array(self.data['time']) - self.data['time'][0]      # starts from zero
        for name, values in self.data.items():
            self.curve_group.create_dataset(name, data=np.array(values))
        self.data_group.file.flush()

    def save_remaining_data(self, error):
        """ after an error, saves the points of the curve that was being measured, and marks it with the error """
        if self.curve_is_unsaved:
            self.save_curve()
            self.curve_group.attrs.create('error', self.data_group.attrs['error'])
            self.data_group.file.flush()
