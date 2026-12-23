# -*- coding: utf-8 -*-
"""
Created on Wed Dec 23 17:05:12 2026

@author: deankos
"""

import os
import threading
import traceback
from PyQt6 import uic
from PyQt6.QtCore import pyqtSignal
from nanomol.utils.interactive_ui import interactive_ui


class experiment(interactive_ui):
    """
    What all experiment windows have in common: start and stop, a check of the settings before the start, the
    measurement in its own thread, its group in the datafile with all its settings, and a safe end, also after an error.
    The settings are locked during a measurement, and errors are shown in the window.

    An experiment window is a subclass with:
    - ui_file, made with Qt Designer. It needs start_pushbutton, stop_pushbutton, description_lineEdit and
      message_label. All other widgets named as in connect_widgets_by_name() are settings, and are saved with each
      measurement.
    - measurement_type, a name saved with each measurement.
    - changeable_settings, the names of the settings that can still be changed during a measurement, if any.
    - setting_problems(), if some settings can prevent a measurement.
    - measure(), the measurement itself. It has to return soon after measurement_is_running becomes False.
    - save_remaining_data(), if measure() can end with data that is not saved yet.
    """

    ui_file = None
    measurement_type = None
    changeable_settings = ()

    state_changed = pyqtSignal()    # a measurement has started or ended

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
        self.start_pushbutton.clicked.connect(self.start_from_window)
        self.stop_pushbutton.clicked.connect(self.stop_measurement)
        self.measurement_is_running = False     # set to False to stop a measurement
        self.measurement_has_ended = True       # True once the outputs are off and the data is saved
        self.measurement_errors = []            # exceptions of the last measurement
        self.state_changed.connect(self.show_state)
        self.show_state()

    def start_from_window(self):
        """ start button: if the measurement can't start, the window shows why """
        try:
            self.start_measurement()
        except Exception as error:
            self.show_message(str(error))

    def start_measurement(self, datafile=None, path=None):
        """
        Starts a measurement in measurement_thread. Raises an error if it can't start. Errors during the measurement are
        in measurement_errors when it has ended.

        datafile, path : hdf5_datafile and str, optional
            the group of a datafile in which the measurement creates its own group, for example when another experiment
            starts this one. If not passed, the measurement is saved in the root group of the datafile of the window
        """
        if not self.measurement_has_ended:
            raise RuntimeError('This window is already measuring.')
        problems = self.setting_problems()
        if problems:
            raise ValueError('\n'.join(problems))
        self.parent_group = self.get_parent_group(datafile, path)
        if self.smu is not None:
            self.smu.reserve(self.measurement_type.replace('_', ' '))
        self.measurement_errors = []
        self.measurement_has_ended = False
        self.measurement_is_running = True
        self.state_changed.emit()
        self.measurement_thread = threading.Thread(target=self.run_measurement)
        self.measurement_thread.start()

    def setting_problems(self):
        """ returns what prevents a measurement with the present settings, as a list of texts for the user """
        return []

    def smu_problems(self, channels, voltages):
        """
        Part of setting_problems() for experiments with an smu.

        channels : list of str
            channels that the measurement needs
        voltages : dict
            {name shown to the user: voltage}, the largest voltages of the measurement

        Returns
        problems : list of str
        """
        smu_name = 'Keithley {}'.format(self.smu.model)
        problems = ['The {} has no channel {}.'.format(smu_name, ch) for ch in channels if ch not in self.smu.channels]
        if len(set(channels)) < len(channels):
            problems.append('The same channel is selected twice.')
        largest_voltage = max(self.smu.voltage_ranges)
        problems += ['{} is {:g} V, but the {} only goes up to {:g} V.'.format(name, voltage, smu_name, largest_voltage)
                     for name, voltage in voltages.items() if abs(voltage) > largest_voltage]
        return problems

    def show_state(self):
        """ locks the settings during a measurement, and shows its errors at the end. Runs in the main thread """
        # what counts is the state now: when this runs, the next measurement may already have started
        for widget, name in self.connected_widgets.items():
            if name not in self.changeable_settings:
                widget.setEnabled(self.measurement_has_ended)
        self.stop_pushbutton.setEnabled(not self.measurement_has_ended)
        self.start_pushbutton.setEnabled(self.measurement_has_ended)
        errors = [''.join(traceback.format_exception_only(error)).strip() for error in self.measurement_errors]
        self.show_message('\n'.join(['The measurement was stopped by an error:', *errors]) if errors else '')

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
        if self.smu is not None:
            self.smu.release()
        self.measurement_errors = cleanup_errors if error is None else [error, *cleanup_errors]
        self.measurement_is_running = False
        self.measurement_has_ended = True
        self.state_changed.emit()
        for exception in cleanup_errors:
            print('Error while ending the measurement:')
            traceback.print_exception(exception)
        if cleanup_errors and error is None:
            # no other error is being raised: raise one, so that whoever started the measurement knows
            raise RuntimeError('measurement did not end correctly, see the errors printed above') from cleanup_errors[0]

    def turn_outputs_off(self, error):
        """ only the channels of this measurement. For error see end_measurement() """
        if self.channels_in_use:
            try:
                self.smu.output_off(self.channels_in_use)
            except Exception as exception:
                raise RuntimeError('The outputs may still be on: {}'.format(exception)) from exception

    def save_error(self, error):
        """ saves the error that stopped the measurement, if any, as attribute 'error' of its group """
        if error is not None and self.data_group is not None:
            self.data_group.attrs.create('error', ''.join(traceback.format_exception(error)))
            self.data_group.file.flush()

    def save_remaining_data(self, error):
        """ saves the data that measure() has not saved yet. For error see end_measurement() """
