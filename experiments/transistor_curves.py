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

    def __init__(self, smu, datafile=None):
        """
        smu : keithley_2600
        datafile : hdf5_datafile, optional
            without it, "save data" has to be off
        """
        super().__init__(smu, datafile)
        voltage_label = 'V_{} [V]'.format(self.curve_label)
        self.live_plot = live_plot([(voltage_label, 'I_{} [A]'.format(self.curve_label)),
                                    (voltage_label, 'I_{} [A]'.format(self.sweep_label))])
        self.plot_layout.addWidget(self.live_plot)
        self.curve_is_unsaved = False       # True from the start of a curve until it is saved

    def get_parent_group(self, datafile, path):
        if datafile is None and not self.save_data_checkBox.isChecked():
            return None
        return super().get_parent_group(datafile, path)

    def setting_problems(self):
        problems = self.smu_problems([self.GS_channel, self.DS_channel], {
            name: getattr(self, name) for name in ('V_DS_min', 'V_DS_max', 'V_GS_min', 'V_GS_max')})
        for label in ('DS', 'GS'):
            if getattr(self, 'V_{}_min'.format(label)) > getattr(self, 'V_{}_max'.format(label)):
                problems.append('V_{0}_min is above V_{0}_max.'.format(label))
        return problems

    def measure(self):
        self.sweep_channel = getattr(self, self.sweep_label + '_channel')
        self.curve_channel = getattr(self, self.curve_label + '_channel')
        self.channels_in_use = [self.sweep_channel, self.curve_channel]
        sweep_voltages = self.get_voltages(self.sweep_label, self.sweep_direction, self.sweep_mode)
        curve_voltages = self.get_voltages(self.curve_label, self.curve_direction, self.curve_mode)
        self.live_plot.clear(number_of_curves=sweep_voltages.size * self.N_measurements)
        # start from the first voltage when the output is turned on
        self.smu.source_voltage(self.sweep_channel, sweep_voltages[0])
        self.smu.output_on(self.sweep_channel)
        for measurement_counter in range(self.N_measurements):
            for sweep_voltage in sweep_voltages:
                self.measure_curve(sweep_voltage, curve_voltages, measurement_counter)
                if not self.measurement_is_running:
                    return
                if self.delay_between_curves != 0:
                    time.sleep(self.delay_between_curves)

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
            all voltages of one loop, in the order in which they are applied
        """
        minimum, maximum, step = [getattr(self, 'V_{}_{}'.format(label, name)) for name in ('min', 'max', 'step')]
        voltages = np.arange(minimum, maximum + step, step)
        if direction == 'negative':
            voltages = np.flip(voltages)
        if mode == 'loop':
            voltages = np.append(voltages, np.flip(voltages))
        return voltages

    def measure_curve(self, sweep_voltage, curve_voltages, measurement_counter):
        """
        Measures and saves one curve, or its first points if the measurement is stopped.

        sweep_voltage : float
            constant voltage of this curve
        curve_voltages : numpy array
        measurement_counter : int
            how many times all curves were measured before
        """
        if self.data_group is not None:
            self.create_curve_group(sweep_voltage, measurement_counter)
        self.data = collections.defaultdict(list)       # dataset name : one value for each point
        self.curve_is_unsaved = True
        self.smu.source_voltage(self.sweep_channel, sweep_voltage)
        self.smu.source_voltage(self.curve_channel, curve_voltages[0])
        self.live_plot.new_curve('V_{}={:g}'.format(self.sweep_label, sweep_voltage))
        self.smu.output_on(self.sweep_channel)
        self.smu.output_on(self.curve_channel)
        if self.wait_before_first_point != 0:
            time.sleep(self.wait_before_first_point)
        start_time = time.time()
        for curve_voltage in curve_voltages:
            self.smu.source_voltage(self.curve_channel, curve_voltage)
            sweep_reading = self.smu.measure(self.sweep_channel)
            curve_reading = self.smu.measure(self.curve_channel)
            self.data['time'].append(time.time() - start_time)
            for label, voltage, (measured_current, measured_voltage, compliance) in (
                    (self.sweep_label, sweep_voltage, sweep_reading), (self.curve_label, curve_voltage, curve_reading)):
                self.data['measured_I_' + label].append(measured_current)
                self.data['measured_V_' + label].append(measured_voltage)
                self.data['calculated_V_' + label].append(voltage)
                self.data['compliance_V_' + label].append(compliance)
            self.live_plot.new_point((curve_reading[1], curve_reading[0]), (curve_reading[1], sweep_reading[0]))
            if not self.measurement_is_running:
                break
            if self.delay_points != 0:
                time.sleep(self.delay_points)
        self.end_curve()
        self.save_curve()

    def end_curve(self):
        """ sets the outputs after each curve """
        raise NotImplementedError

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
        if self.data_group is None or not self.data:
            return
        self.data['time'] = np.array(self.data['time']) - self.data['time'][0]      # starts from zero
        for name, values in self.data.items():
            self.curve_group.create_dataset(name, data=np.array(values))
        self.data_group.file.flush()

    def save_remaining_data(self, error):
        """ after an error, saves the points of the curve that was being measured, and marks it with the error """
        if self.curve_is_unsaved:
            self.save_curve()
            if self.data_group is not None:
                self.curve_group.attrs.create('error', self.data_group.attrs['error'])
                self.data_group.file.flush()
