# -*- coding: utf-8 -*-
"""
Created on Mon Sep  4 17:50:35 2023

@author: deankos
"""

import collections
import math
import os
import threading
import time
from nanomol.experiments.transistor_experiment import transistor_experiment
from nanomol.utils.live_plot import live_plot


class current_vs_time(transistor_experiment):
    """
    Window to measure both currents of a transistor over time, at constant V_GS and V_DS. The voltages can be changed
    during the measurement, and so can the duration. A duration of -1 measures until stopped.

    With 'none' as gate channel, only the drain is used: for two-terminal devices, or a Keithley with one channel.
    The data is saved while it is measured, see save_interval.
    """

    ui_file = 'current_vs_time.ui'
    measurement_type = 'current_vs_time'
    changeable_settings = ('V_GS', 'V_DS', 'duration')

    save_interval = 10      # s, what is lost at most if the program or the computer stops
    chunk_size = 1024       # points of each block in the datafile, for data that grows

    def __init__(self, smu, datafile, recorded_instruments=None):
        """ see transistor_experiment """
        super().__init__(smu, datafile, recorded_instruments)
        largest_voltage = max(self.smu.voltage_ranges)
        for spinbox in (self.V_GS_doubleSpinBox, self.V_DS_doubleSpinBox):
            spinbox.setRange(-largest_voltage, largest_voltage)
        self.live_plot = live_plot([('time [s]', 'I_GS [A]'), ('time [s]', 'I_DS [A]')])
        self.plot_layout.addWidget(self.live_plot)
        self.GS_channel_comboBox.currentTextChanged.connect(self.show_gate)
        self.number_of_saved_points = 0     # of the present measurement

    def show_gate(self, GS_channel):
        """ without a gate channel there is no gate voltage and no gate current """
        I_GS_plot, _ = self.live_plot.plots
        has_gate = GS_channel != 'none'
        self.V_GS_doubleSpinBox.setEnabled(has_gate)
        I_GS_plot.setVisible(has_gate)

    def get_voltages(self):
        """ returns the voltages set in the window now, {'DS': voltage, 'GS': voltage}, for the channels in use """
        return {label: getattr(self, 'V_' + label) for label in self.get_channels()}

    def setting_problems(self):
        voltages = self.get_voltages()
        return self.smu_problems([(ch, {'V_' + label: voltages[label]}) for label, ch in self.get_channels().items()])

    def measure(self):
        self.live_plot.clear()
        self.live_plot.new_curve()
        voltages = requested_voltages = self.get_voltages()
        for label, voltage in voltages.items():
            self.smu.source_voltage(self.channels[label], voltage)
        self.smu.output_on(self.channels_in_use)
        self.start_points()
        last_save_time = self.first_point_time
        number_of_points = 0
        while self.measurement_is_running:
            now = time.perf_counter()
            duration = self.duration    # read only once, as it can be changed at any moment
            end_time = math.inf if duration == -1 else self.first_point_time + duration
            self.set_remaining_time(end_time - now)
            if now >= end_time:
                break
            # all points follow a clock: after a slow one, the next ones catch up
            waiting_time = min(self.first_point_time + number_of_points * self.time_per_point, end_time) - now
            if waiting_time > 0:
                # in short steps, to react quickly to the stop button and to a new duration
                time.sleep(min(waiting_time, self.check_interval))
                continue
            if self.get_voltages() != requested_voltages:
                requested_voltages = self.get_voltages()
                problems = self.setting_problems()
                if problems:
                    self.add_warning('Not applied: ' + ' '.join(problems))
                else:
                    voltages = requested_voltages
            readings = self.measure_point(voltages)
            number_of_points += 1
            point_time = self.data['time'][-1]
            I_GS, _ = readings.get('GS', (math.nan, math.nan))
            I_DS, _ = readings['DS']
            self.live_plot.new_point((point_time, I_GS), (point_time, I_DS))
            if time.perf_counter() - last_save_time > self.save_interval:
                self.save_points()
                # in the background, because it can take 0.2 s: the next points would be late
                threading.Thread(target=self.write_to_disk).start()
                last_save_time = time.perf_counter()

    def save_points(self):
        """ adds the points in data to the datafile, and empties data """
        number_of_points = self.number_of_saved_points + len(self.data['time'])
        for name, values in self.data.items():
            if name not in self.data_group:
                self.data_group.create_dataset(name, data=values, maxshape=(None,), chunks=(self.chunk_size,))
            else:
                # by position and not at the end: if saving failed halfway, the next try writes the same points again
                self.data_group[name].resize((number_of_points,))
                self.data_group[name][self.number_of_saved_points:] = values
        self.data_group.file.flush()
        self.number_of_saved_points = number_of_points
        self.data = collections.defaultdict(list)

    def write_to_disk(self):
        """ otherwise the operating system keeps the saved data in memory for a while, and a power cut would lose it """
        os.fsync(self.data_group.file.id.get_vfd_handle())

    def save_remaining_data(self, error):
        """ the points since the last time that data was saved """
        try:
            if self.data:
                self.save_points()
            if self.number_of_saved_points > 0:
                self.write_to_disk()
        finally:    # also after an error, so that nothing of this measurement ends up in the next one
            self.data = collections.defaultdict(list)
            self.number_of_saved_points = 0


if __name__ == '__main__' :
    
    from PyQt6 import QtWidgets
    from nanomol.instruments.keithley_2600 import keithley_2600, keithley_2600_ui
    from nanomol.utils.hdf5_datafile import hdf5_datafile
    from nanomol.utils.hdf5_viewer import hdf5_viewer
    
    datafile = hdf5_datafile(mode='x')
    smu = keithley_2600('GPIB0::27::INSTR')
    
    experiment_app = QtWidgets.QApplication([])
    
    experiment = current_vs_time(smu, datafile)
    datafile_viewer = hdf5_viewer(datafile)
    smu_ui = keithley_2600_ui(smu)
    experiment.show()
    smu_ui.show()
    datafile_viewer.show()
    
    experiment_app.exec()
