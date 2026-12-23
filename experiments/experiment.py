# -*- coding: utf-8 -*-
"""
Created on Wed Dec 23 17:05:12 2026

@author: deankos
"""

import os
import threading
import traceback
from PyQt6 import uic
from nanomol.utils.interactive_ui import interactive_ui


class experiment(interactive_ui):
    """
    What all experiment windows have in common: start and stop, the measurement in its own thread, its group in the
    datafile with all its settings, and a safe end, also after an error.

    An experiment window is a subclass with:
    - ui_file, made with Qt Designer. It needs start_pushbutton, stop_pushbutton and description_lineEdit. All other
      widgets named as in connect_widgets_by_name() are settings, and are saved with each measurement.
    - measurement_type, a name saved with each measurement.
    - measure(), the measurement itself. It has to return soon after measurement_is_running becomes False.
    - save_remaining_data(), if measure() can end with data that is not saved yet.
    """

    ui_file = None
    measurement_type = None

    def __init__(self, smu, datafile):
        """
        smu : keithley_2600 or None
            None if the experiment doesn't use one
        datafile : hdf5_datafile
            where the measurements are saved
        """
        super().__init__()
        self.smu = smu
        self.datafile = datafile
        uic.loadUi(os.path.join(os.path.dirname(__file__), self.ui_file), self)
        self.connect_widgets_by_name()
        self.start_pushbutton.clicked.connect(self.start_measurement)
        self.stop_pushbutton.clicked.connect(self.stop_measurement)
        self.measurement_is_running = False     # set to False to stop a measurement

    def start_measurement(self, *args, datafile=None, path=None):
        """
        Starts a measurement in measurement_thread, unless one is already running.

        datafile, path : hdf5_datafile and str, optional
            the group of a datafile in which the measurement creates its own group, for example when another experiment
            starts this one. If not passed, the measurement is saved in the root group of the datafile of the window
        """
        # *args takes the argument that Qt passes when a button is clicked
        if self.measurement_is_running:
            return
        self.parent_group = self.get_parent_group(datafile, path)
        self.measurement_is_running = True
        self.measurement_thread = threading.Thread(target=self.run_measurement)
        self.measurement_thread.start()

    def get_parent_group(self, datafile, path):
        """ group in which the measurement creates its own group. For the arguments see start_measurement() """
        return self.datafile if datafile is None else datafile[path]

    def stop_measurement(self):
        self.measurement_is_running = False

    def run_measurement(self):
        """ the whole measurement, from start to end. Runs in measurement_thread """
        self.data_group = None
        self.channels_in_use = []
        error = None
        try:
            if self.parent_group is not None:
                self.create_data_group()
            self.measure()
        except BaseException as exception:
            error = exception
            raise
        finally:
            # always runs, also when the measurement is stopped by an error
            self.end_measurement(error)

    def create_data_group(self):
        """ creates data_group, the group of this measurement, named after its description, and saves all settings """
        name = self.datafile.get_unique_group_name(self.parent_group, basename=self.description)
        self.data_group = self.parent_group.create_group(name)
        attributes = {'measurement_type': self.measurement_type, 'timestamp': self.datafile.timestamp(),
                      **self.get_settings()}
        if self.smu is not None:
            attributes.update({'keithley_' + name: value for name, value in self.smu.get_settings().items()})
        for name, value in attributes.items():
            self.data_group.attrs.create(name, value)

    def measure(self):
        """
        The measurement itself, written by each experiment. It adds the smu channels that it uses to channels_in_use
        before turning them on, and saves its data in data_group.
        """
        raise NotImplementedError

    def end_measurement(self, error):
        """
        Called at the end of every measurement, also when it was stopped by an error. Turns the outputs off and saves
        what is not saved yet. Each step is tried even if the previous one fails.

        error : BaseException or None
            exception that stopped the measurement. None if it ended normally or was stopped by the user
        """
        cleanup_errors = []
        for cleanup in (self.turn_outputs_off, self.save_error, self.save_remaining_data):
            try:
                cleanup(error)
            except Exception as exception:
                cleanup_errors.append(exception)
        self.measurement_is_running = False
        for exception in cleanup_errors:
            print('Error while ending the measurement:')
            traceback.print_exception(exception)
        if cleanup_errors and error is None:
            # no other error is being raised: raise one, so that whoever started the measurement knows
            raise RuntimeError('measurement did not end correctly, see the errors printed above') from cleanup_errors[0]

    def turn_outputs_off(self, error):
        """ only the channels of this measurement. For error see end_measurement() """
        if self.channels_in_use:
            self.smu.output_off(self.channels_in_use)

    def save_error(self, error):
        """ saves the error that stopped the measurement, if any, as attribute 'error' of its group """
        if error is not None and self.data_group is not None:
            self.data_group.attrs.create('error', ''.join(traceback.format_exception(error)))
            self.data_group.file.flush()

    def save_remaining_data(self, error):
        """ saves the data that measure() has not saved yet. For error see end_measurement() """
