# -*- coding: utf-8 -*-
"""
Created on Wed Dec 23 18:08:15 2026

@author: deankos
"""

import collections
import time
from nanomol.experiments.experiment import experiment


class transistor_experiment(experiment):
    """
    What experiments with a transistor have in common: a series of points. In each point the gate and drain voltages are
    set, and both currents are read at the same time. The points follow a fixed clock, see time_per_point.

    The window needs GS_channel_comboBox and DS_channel_comboBox, time_per_point_doubleSpinBox and
    minimum_time_per_point_label.
    """

    # s, in each point, from setting the voltages to reading the currents. A setting of the window in some experiments
    wait_before_reading = 0

    def __init__(self, smu, datafile):
        """
        smu : keithley_2600
        datafile : hdf5_datafile
        """
        super().__init__(smu, datafile)
        self.data = collections.defaultdict(list)       # dataset name : one value for each point
        self.time_per_point_doubleSpinBox.valueChanged.connect(self.show_minimum_time_per_point)
        self.smu.signals.nplc_changed.connect(self.show_minimum_time_per_point)
        self.show_minimum_time_per_point()

    def show_minimum_time_per_point(self):
        """ in red if time_per_point is below it: the measurement then takes the minimum """
        minimum = round(self.smu.measure_point_duration(self.wait_before_reading), 3)
        self.minimum_time_per_point_label.setText('minimum time per point: {:.3f} s'.format(minimum))
        is_too_short = 0 < self.time_per_point < minimum
        self.minimum_time_per_point_label.setStyleSheet('color: red' if is_too_short else '')

    def get_channels(self):
        """ returns {'DS': channel, 'GS': channel}, without 'GS' if its channel is 'none' """
        channels = {'DS': self.DS_channel, 'GS': self.GS_channel}
        return {label: ch for label, ch in channels.items() if ch != 'none'}

    def prepare(self):
        self.channels = self.get_channels()
        self.channels_in_use = list(self.channels.values())
        self.labels_at_current_limit = set()

    def start_points(self):
        """ to call before the first point, and before the first point of each curve """
        self.data = collections.defaultdict(list)
        self.first_point_time = time.perf_counter()

    def measure_point(self, voltages):
        """
        Measures one point and stores it in data. Its time is that of setting the voltages.

        voltages : dict
            {'DS': voltage, 'GS': voltage}, in V

        Returns
        readings : dict
            {'DS': (current, voltage), 'GS': (current, voltage)}, as measured in A and V
        """
        point_time = time.perf_counter() - self.first_point_time
        readings = self.smu.measure_point({self.channels[label]: voltage for label, voltage in voltages.items()},
                                          self.wait_before_reading)
        self.data['time'].append(point_time)
        for label, voltage in voltages.items():
            measured_current, measured_voltage, compliance = readings[self.channels[label]]
            self.data['measured_I_' + label].append(measured_current)
            self.data['measured_V_' + label].append(measured_voltage)
            self.data['calculated_V_' + label].append(voltage)
            self.data['compliance_V_' + label].append(compliance)
            if compliance and label not in self.labels_at_current_limit:
                self.labels_at_current_limit.add(label)
                self.add_warning('I_{} reached the current limit, first at {}.'.format(label, ', '.join(
                    'V_{} = {:g} V'.format(name, V) for name, V in voltages.items())))
        return {label: readings[self.channels[label]][:2] for label in voltages}
