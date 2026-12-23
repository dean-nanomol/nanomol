# -*- coding: utf-8 -*-
"""
Created on Mon Sep  4 17:50:35 2023

@author: deankos
"""

import threading
import time
import traceback
import os
from PyQt6 import QtWidgets, uic
from nanomol.instruments.keithley_2600 import keithley_2600, keithley_2600_ui
from nanomol.utils.interactive_ui import interactive_ui
from nanomol.utils.live_plot import live_plot
from nanomol.utils.hdf5_datafile import hdf5_datafile
from nanomol.utils.hdf5_viewer import hdf5_viewer
from nanomol.utils.growable_buffer import growable_buffer

class current_vs_time(interactive_ui):
    """
    Class to measure transistor output over time. Set V_GS and V_DS and start measurement.
    Measurements always record time and measured V and I values for both channels.
    The measurement ends after the duration set, or runs until stopped if the duration is -1.
    """

    measurement_type = 'current_vs_time'
    
    def __init__(self, datafile, smu):
        super().__init__()
        self.datafile = datafile
        self.smu = smu
        ui_file_path = os.path.join(os.path.dirname(__file__), 'current_vs_time.ui')
        uic.loadUi(ui_file_path, self)
        self.connect_widgets_by_name()
        self.start_pushbutton.clicked.connect(self.start_measurement)
        self.stop_pushbutton.clicked.connect(self.stop_measurement)
        self.shutdown_pushbutton.clicked.connect(self.shutdown)
        self.live_plot = live_plot([('time [s]', 'I_GS [A]'), ('time [s]', 'I_DS [A]')])
        self.plot_layout.addWidget(self.live_plot)
        self.measurement_is_running = False
        
    def start_measurement(self, *args, datafile=None, path=None):
        """
        datafile : hdf5 datafile [optional, default=None]
            hdf5 data file where data of the measurement will be saved. Useful when calling externally.
            If passed must also pass path. If not passed defaults to the datafile given at object creation.
        
        path : str [optional, default=None]
            Path to hdf5 group within passed datafile where data is to be saved.
            Usually generated within calling environment using hdf5_group.name
            If not passed defaults to saving in root group of the default datafile.
        """
        # *args captures unnecessary arguments passed by qt buttons
        if self.measurement_is_running:  # do nothing if measurement is already running
            return
        if datafile is not None:
            self.data_path = datafile[path]
        else:
            self.data_path = self.datafile
        self.measurement_is_running = True
        self.measurement_thread = threading.Thread(target=self.run_measurement)
        self.measurement_thread.start()
            
    def stop_measurement(self):
        if self.measurement_is_running:
            self.measurement_is_running = False
            
    def run_measurement(self):
        # used by end_measurement() to know which outputs to turn off and whether there is data to save
        self.channels_in_use = [self.GS_channel, self.DS_channel]
        self.unsaved_data = False
        error = None
        try:
            self.live_plot.clear()
            self.configure_measurement()
            self.unsaved_data = True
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
                if self.duration != -1 and t > self.duration:
                    self.measurement_is_running = False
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
        except BaseException as exception:
            error = exception
            raise
        finally:
            # always runs, also when the measurement is stopped by an error
            self.end_measurement(error)
        
    def end_measurement(self, error=None):
        """
        Called at the end of every measurement, also when the measurement is stopped by an error.
        Turns off the smu outputs and saves the data measured. After an error, the error message is saved
        as attribute 'error' of the data group. Each step is attempted even if the previous one fails.
        
        error : BaseException or None
            exception that stopped the measurement. None if it ended normally or was stopped by the user.
        """
        cleanup_errors = []
        for ch in self.channels_in_use:
            try:
                self.smu.output_off(ch)
            except Exception as exception:
                cleanup_errors.append(exception)
        if self.unsaved_data:
            # set before saving, so that data is not saved twice
            self.unsaved_data = False
            try:
                self.save_data(error)
            except Exception as exception:
                cleanup_errors.append(exception)
        self.measurement_is_running = False
        for exception in cleanup_errors:
            print('Error while ending the measurement:')
            traceback.print_exception(type(exception), exception, exception.__traceback__)
        if len(cleanup_errors) > 0 and error is None:
            # no other error is being raised: raise one, so that whoever started the measurement knows
            raise RuntimeError('measurement did not end correctly, see the errors printed above') from cleanup_errors[0]
        
    def configure_measurement(self):
        self.initialise_datasets()
        self.timestamp = self.datafile.timestamp()
        
    def initialise_datasets(self):
        # numpy arrays that grow geometrically: appending a point does not reallocate
        self.data = growable_buffer(['time', 'measured_V_GS', 'measured_I_GS', 'measured_V_DS', 'measured_I_DS'])
        
    def save_data(self, error=None):
        """
        write data to hdf5 datafile
        
        error : BaseException, optional
            exception that stopped the measurement, saved as attribute 'error' of the data group
        """
        active_group = self.datafile.get_unique_group_name(self.data_path, basename=self.description, max_N=100)
        self.active_group =  self.data_path.create_group(active_group)
        self.active_group.attrs.create('measurement_type', self.measurement_type)
        self.active_group.attrs.create('timestamp', self.timestamp)
        for key, value in self.get_settings().items():
            self.active_group.attrs.create(key, value)
        if error is not None:
            self.active_group.attrs.create('error', ''.join(traceback.format_exception(type(error), error, error.__traceback__)))
        for dataset_name, data in self.data.items():
            self.active_group.create_dataset(dataset_name, data=data )
        self.data_path.file.flush()
        # smu settings are read last, so that the data is already saved if the smu does not respond
        for key, value in self.smu.get_settings().items():
            self.active_group.attrs.create('keithley_{}'.format(key), value)
        self.data_path.file.flush()
    
    def shutdown(self):
        self.datafile.close()
        self.smu.close()
        
if __name__ == '__main__' :
    
    datafile = hdf5_datafile(mode='x')
    smu = keithley_2600('GPIB0::27::INSTR')
    
    experiment_app = QtWidgets.QApplication([])
    
    experiment = current_vs_time(datafile, smu)
    datafile_viewer = hdf5_viewer(datafile)
    smu_ui = keithley_2600_ui(smu)
    experiment.show()
    smu_ui.show()
    datafile_viewer.show()
    
    experiment_app.exec()