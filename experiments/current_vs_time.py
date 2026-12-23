# -*- coding: utf-8 -*-
"""
Created on Mon Sep  4 17:50:35 2023

@author: deankos
"""

import math
import time
from nanomol.experiments.experiment import experiment
from nanomol.utils.growable_buffer import growable_buffer
from nanomol.utils.live_plot import live_plot


class current_vs_time(experiment):
    """
    Window to measure both currents of a transistor over time, at constant V_GS and V_DS. The voltages can be changed
    during the measurement, and so can the duration. A duration of -1 measures until stopped.
    """

    ui_file = 'current_vs_time.ui'
    measurement_type = 'current_vs_time'
    changeable_settings = ('V_GS', 'V_DS', 'duration')

    def __init__(self, smu, datafile):
        super().__init__(smu, datafile)
        self.shutdown_pushbutton.clicked.connect(self.shutdown)
        self.live_plot = live_plot([('time [s]', 'I_GS [A]'), ('time [s]', 'I_DS [A]')])
        self.plot_layout.addWidget(self.live_plot)
        self.state_changed.connect(lambda: self.shutdown_pushbutton.setEnabled(self.measurement_has_ended))
        self.data = None    # measured data that is not saved yet

    def setting_problems(self):
        return self.smu_problems([(self.GS_channel, {'V_GS': self.V_GS}), (self.DS_channel, {'V_DS': self.V_DS})])

    def measure(self):
        self.channels_in_use = [self.GS_channel, self.DS_channel]
        # numpy arrays that grow geometrically: appending a point does not reallocate
        self.data = growable_buffer(['time', 'measured_V_GS', 'measured_I_GS', 'measured_V_DS', 'measured_I_DS'])
        self.live_plot.clear()
        self.live_plot.new_curve()
        self.smu.source_voltage(self.GS_channel, self.V_GS)
        self.smu.source_voltage(self.DS_channel, self.V_DS)
        active_V_GS = self.V_GS
        active_V_DS = self.V_DS
        # monotonic clock: not affected by a clock adjustment during a long measurement
        t0 = time.monotonic()
        t = 0
        self.smu.output_on(self.GS_channel)
        self.smu.output_on(self.DS_channel)
        while self.measurement_is_running:
            duration = self.duration    # read only once, as it can be changed at any moment
            if duration != -1 and t > duration:
                self.measurement_is_running = False
            self.set_remaining_time(math.inf if duration == -1 else duration - t)
            if self.V_GS != active_V_GS:
                # set voltage only if changed
                self.smu.source_voltage(self.GS_channel, self.V_GS)
            if self.V_DS != active_V_DS:
                self.smu.source_voltage(self.DS_channel, self.V_DS)
            # timestamp before the reads, so that it refers to the moment the value was asked for
            t = time.monotonic() - t0
            measured_I_GS, measured_V_GS, _ = self.smu.measure(self.GS_channel)
            measured_I_DS, measured_V_DS, _ = self.smu.measure(self.DS_channel)
            self.data.append('time', t)
            self.data.append('measured_V_GS', measured_V_GS)
            self.data.append('measured_I_GS', measured_I_GS)
            self.data.append('measured_V_DS', measured_V_DS)
            self.data.append('measured_I_DS', measured_I_DS)
            self.live_plot.new_point((t, measured_I_GS), (t, measured_I_DS))

    def save_remaining_data(self, error):
        """ all data is saved here, at the end of the measurement """
        if self.data is None:       # the measurement did not start
            return
        data, self.data = self.data, None       # not saved again if the next measurement does not start
        for name, values in data.items():
            self.data_group.create_dataset(name, data=values)
        self.data_group.file.flush()

    def shutdown(self):
        self.datafile.close()
        self.smu.close()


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
