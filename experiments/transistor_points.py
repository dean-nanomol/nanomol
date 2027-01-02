# -*- coding: utf-8 -*-
"""
Created on Wed Dec 23 18:08:15 2026

@author: deankos
"""

import collections
import time
from nanomol.experiments.experiment import experiment


class transistor_points(experiment):
    """
    What experiments with a transistor have in common: a series of points. In each point the gate and drain voltages are
    set, and both currents are read at the same time. The points follow a fixed clock, see time_per_point.

    Other instruments can be recorded with the transistor, see recorded_instruments in __init__. An LED is then switched
    and measured in each point, together with the transistor.

    The window needs GS_channel_comboBox and DS_channel_comboBox, time_per_point_doubleSpinBox,
    minimum_time_per_point_label and recorded_instruments_label.
    """

    # s, in each point, from setting the voltages to reading the currents. A setting of the window in some experiments
    wait_before_reading = 0
    plot_first = ()     # names of the datasets that come first in a viewer, see get_plot_order()

    def __init__(self, smu, datafile, recorded_instruments=None):
        """
        smu : keithley_2600
        datafile : hdf5_datafile
        recorded_instruments : dict, optional
            {name: window of the instrument}. Their settings are saved with each measurement as attributes named
            <name>_<setting>, from get_settings() of the window. With the name 'LED', a keithley_2600_LED_driver_ui, the
            LED is also switched and measured in each point
        """
        super().__init__(smu, datafile)
        self.recorded_instruments = recorded_instruments or {}
        self.recorded_instruments_label.setText('also recording: ' + ', '.join(
            window.windowTitle() for window in self.recorded_instruments.values()))
        self.recorded_instruments_label.setVisible(bool(self.recorded_instruments))
        self.LED = self.recorded_instruments.get('LED')
        if self.LED is not None:
            self.smus.append(self.LED.smu)
        self.data = collections.defaultdict(list)       # {dataset name: [one value for each point]}
        self.units = {}                                 # {dataset name: unit}
        self.plot_axes = {}                             # {dataset name: 'x' or 'y'}
        self.time_per_point_doubleSpinBox.valueChanged.connect(self.show_minimum_time_per_point)
        self.smu.signals.nplc_changed.connect(self.show_minimum_time_per_point)
        self.show_minimum_time_per_point()

    def minimum_time_per_point(self):
        """ in s """
        minimum = max(smu.measure_point_duration(self.wait_before_reading) for smu in self.smus)
        # the LED is measured at the same time as the rest, so it only adds the time of its commands
        return minimum if self.LED is None else minimum + self.LED.smu.measure_point_overhead

    def planned_time_per_point(self):
        """ in s, 0 if the points follow each other as fast as possible """
        return max(self.time_per_point, self.minimum_time_per_point()) if self.time_per_point > 0 else 0

    def show_minimum_time_per_point(self):
        """ in red if time_per_point is below it: the measurement then takes the minimum """
        minimum = round(self.minimum_time_per_point(), 3)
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
        self.labels_at_limit = set()        # see warn_of_limit()
        for name, window in self.recorded_instruments.items():
            self.save_attributes({'{}_{}'.format(name, setting): value
                                  for setting, value in window.get_settings().items()})
        if self.LED is not None:
            self.LED.stop_pulses()      # until the first point
            on_time, off_time = self.LED.get_pulse_times(self.planned_time_per_point())
            is_rounded = abs(on_time - self.LED.pulse_on_time) + abs(off_time - self.LED.pulse_off_time) > 1e-6
            if self.LED.light == 'pulses' and is_rounded:
                self.add_warning('The LED pulses last whole points: {:g} s on, {:g} s off.'.format(on_time, off_time))

    def start_points(self):
        """ to call before the first point, and before the first point of each curve """
        self.data = collections.defaultdict(list)
        self.number_of_points = 0       # measured since then
        self.first_point_time = time.perf_counter()

    def add_value(self, name, value, plot_axis, unit=''):
        """
        Adds the value of one point to a dataset.

        plot_axis : str
            where a viewer plots the dataset, unless the user chooses something else. 'x' for what the experiment varies
            or follows, such as the time or a voltage (set or measured), 'y' for what comes out
        """
        self.data[name].append(value)
        self.units[name] = unit
        self.plot_axes[name] = plot_axis

    def create_dataset(self, group, name, **options):
        """
        Creates the dataset with the values that are in data. Saves its unit, and how a viewer plots it: see add_value()
        and get_plot_order(). For options see h5py.
        """
        dataset = group.create_dataset(name, data=self.data[name], **options)
        dataset.attrs['unit'] = self.units[name]
        dataset.attrs['plot_axis'] = self.plot_axes[name]
        dataset.attrs['plot_order'] = self.get_plot_order(name)

    def get_plot_order(self, name):
        """
        Returns the place of a dataset among those with the same plot_axis. A viewer starts with 1, and offers the
        others in this order: first those in plot_first, then the rest as they were added.
        """
        names = [*self.plot_first, *[other for other in self.plot_axes if other not in self.plot_first]]
        same_axis = [other for other in names if self.plot_axes.get(other) == self.plot_axes[name]]
        return same_axis.index(name) + 1

    def measure_point(self, voltages):
        """
        Measures one point and stores it in data. Its time is that of setting the voltages, right after the LED.

        voltages : dict
            {'DS': voltage, 'GS': voltage}, in V

        Returns
        readings : dict
            {'DS': (current, voltage), 'GS': (current, voltage)}, as measured in A and V
        """
        if self.LED is not None:
            # the pulses follow the planned times: with the real ones, a late point would switch the light too early
            time_per_point = self.planned_time_per_point()
            self.LED.start_point(self.number_of_points * time_per_point if time_per_point > 0
                                 else time.perf_counter() - self.first_point_time,
                                 time_per_point, self.wait_before_reading)
        self.number_of_points += 1
        point_time = time.perf_counter() - self.first_point_time
        readings = self.smu.measure_point({self.channels[label]: voltage for label, voltage in voltages.items()},
                                          self.wait_before_reading)
        if self.LED is not None:
            LED_output, LED_current, LED_voltage, LED_compliance = self.LED.finish_point()
            self.add_value('LED_output', LED_output, 'x')
            self.add_value('measured_I_LED', LED_current, 'y', 'A')
            self.add_value('measured_V_LED', LED_voltage, 'y', 'V')
            if LED_output and LED_compliance:
                self.warn_of_limit('LED', 'The LED reached its limit, see its window.')
        self.add_value('time', point_time, 'x', 's')
        for label, voltage in voltages.items():
            measured_current, measured_voltage, is_at_limit = readings[self.channels[label]]
            self.add_value('set_V_' + label, voltage, 'x', 'V')
            self.add_value('measured_V_' + label, measured_voltage, 'x', 'V')
            self.add_value('measured_I_' + label, measured_current, 'y', 'A')
            self.add_value('I_{}_at_limit'.format(label), is_at_limit, 'y')
            if is_at_limit:
                self.warn_of_limit(label, 'I_{} reached the current limit, first at {}.'.format(label, ', '.join(
                    'V_{} = {:g} V'.format(name, V) for name, V in voltages.items())))
        return {label: readings[self.channels[label]][:2] for label in voltages}

    def warn_of_limit(self, label, warning):
        """ label : 'DS', 'GS' or 'LED'. Only the first warning of each one in a measurement is shown """
        if label not in self.labels_at_limit:
            self.labels_at_limit.add(label)
            self.add_warning(warning)
