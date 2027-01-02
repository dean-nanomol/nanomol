# -*- coding: utf-8 -*-
"""
Created on Wed Dec 23 17:05:12 2026

@author: deankos
"""

import math
import os
import threading
import time
import traceback
from PyQt6 import uic
from PyQt6.QtCore import pyqtSignal
from nanomol.utils.interactive_ui import interactive_ui


def format_duration(seconds):
    """ duration in s as hours, minutes and seconds, e.g. 3725.3 -> '1 h 02 min 05.3 s', 65 -> '1 min 05.0 s' """
    minutes, seconds = divmod(round(seconds, 1), 60)
    hours, minutes = divmod(int(minutes), 60)
    if hours > 0:
        return '{} h {:02d} min {:04.1f} s'.format(hours, minutes, seconds)
    if minutes > 0:
        return '{} min {:04.1f} s'.format(minutes, seconds)
    return '{:.1f} s'.format(seconds)


class experiment(interactive_ui):
    """
    What all experiment windows have in common: start and stop, a check of the settings before the start, the
    measurement in its own thread, its group in the datafile with all its settings, and a safe end, also after an error.
    The settings are locked during a measurement, and the window shows its progress and errors.

    An experiment window is a subclass with:
    - ui_file, made with Qt Designer. It needs start_pushbutton, stop_pushbutton, description_lineEdit, progressBar,
      elapsed_time_label, remaining_time_label and message_label. All other widgets named as in
      connect_widgets_by_name() are settings, and are saved with each measurement.
    - measurement_type, a name saved with each measurement, also in the name of its group.
    - changeable_settings, the names of the settings that can still be changed during a measurement, if any.
    - setting_problems(), if some settings can prevent a measurement.
    - expected_duration(), how long a measurement takes with the present settings.
    - prepare(), if the smu needs settings of its own for the measurement. The settings of the smu are saved after it.
    - measure(), the measurement itself. It has to return soon after measurement_is_running becomes False, and calls
      set_remaining_time() from time to time.
    - save_remaining_data(), if measure() can end with data that is not saved yet.
    """

    ui_file = None
    measurement_type = None
    changeable_settings = ()

    check_interval = 0.05       # s, how often a wait checks whether the measurement was stopped
    progress_bar_steps = 1000   # finer than the 1 % shown in its text, so that it advances smoothly

    state_changed = pyqtSignal()        # a measurement has started, ended, or has a new warning
    progress_changed = pyqtSignal()
    measurement_saved = pyqtSignal(str)     # at the end of a measurement, the full name of its group in the datafile

    def __init__(self, smu, datafile):
        """
        smu : keithley_2600 or None
            None if the experiment doesn't use one
        datafile : hdf5_datafile
            where the measurements are saved
        """
        super().__init__()
        self.smu = smu
        self.smus = [] if smu is None else [smu]    # all that a measurement reserves for itself
        self.datafile = datafile
        uic.loadUi(os.path.join(os.path.dirname(__file__), self.ui_file), self)
        self.connect_widgets_by_name()
        self.start_pushbutton.clicked.connect(self.start_from_window)
        self.stop_pushbutton.clicked.connect(self.stop_measurement)
        self.measurement_is_running = False     # set to False to stop a measurement
        self.measurement_has_ended = True       # True once the outputs are off and the data is saved
        self.measurement_errors = []            # exceptions of the last measurement
        self.warnings = []                      # see add_warning()
        self.start_time = None                  # of the last measurement, as given by time.perf_counter()
        self.expected_end_time = math.inf       # infinite if the measurement only ends when it is stopped
        self.state_changed.connect(self.show_state)
        self.progress_changed.connect(self.show_progress)
        self.show_state()

    def start_from_window(self):
        """ start button: if the measurement can't start, the window shows why """
        try:
            self.start_measurement()
        except Exception as error:
            self.show_message(str(error))

    def start_measurement(self, data_group=None):
        """
        Starts a measurement in measurement_thread. Raises an error if it can't start. Errors during the measurement are
        in measurement_errors when it has ended.

        data_group : h5py group, optional
            where the measurement is saved, a new group in the datafile of the window, for example when another
            experiment starts this one. If not passed, the measurement makes its own group in the root of the datafile
        """
        if not self.measurement_has_ended:
            raise RuntimeError('This window is already measuring.')
        self.reserved_smus = []
        try:
            # reserved before the checks, because another measurement can change the settings of the smu for itself
            for smu in self.smus:
                smu.reserve(self.measurement_type.replace('_', ' '))
                self.reserved_smus.append(smu)
            problems = self.setting_problems()
            if problems:
                raise ValueError('\n'.join(problems))
        except Exception:
            self.release_smus()
            raise
        self.data_group = data_group
        self.measurement_errors = []
        self.warnings = []
        self.measurement_has_ended = False
        self.measurement_is_running = True
        self.state_changed.emit()
        self.measurement_thread = threading.Thread(target=self.run_measurement)
        self.measurement_thread.start()

    def release_smus(self):
        for smu in self.reserved_smus:
            smu.release()

    def setting_problems(self):
        """ returns what prevents a measurement with the present settings, as a list of texts for the user """
        return []

    def expected_duration(self):
        """ duration of a measurement with the present settings, in s. math.inf if it only ends when it is stopped """
        raise NotImplementedError

    def smu_problems(self, voltages):
        """
        Part of setting_problems() for experiments with an smu.

        voltages : list of (str, dict)
            for each channel that the measurement needs, its name and its largest voltages, {name shown to the user: V}

        Returns
        problems : list of str
        """
        smu_name = 'Keithley {}'.format(self.smu.model)
        channels = [ch for ch, _ in voltages]
        problems = ['The {} has no channel {}.'.format(smu_name, ch) for ch in channels if ch not in self.smu.channels]
        if len(set(channels)) < len(channels):
            problems.append('The same channel is selected twice.')
        if problems:
            return problems
        largest_voltage = max(self.smu.voltage_ranges)
        settings = self.smu.get_settings()
        for ch, channel_voltages in voltages:
            voltage_range = settings[ch + '_voltage_source_range']
            for name, voltage in channel_voltages.items():
                if abs(voltage) > largest_voltage:
                    problems.append('{} is {:g} V, but the {} only goes up to {:g} V.'.format(
                        name, voltage, smu_name, largest_voltage))
                elif voltage_range != 'auto' and abs(voltage) > voltage_range:
                    problems.append('{} is {:g} V, but the voltage source range of channel {} is set to {:g} V. Choose '
                                    '"auto" or a larger one.'.format(name, voltage, ch, voltage_range))
        return problems

    def show_state(self):
        """ locks the settings during a measurement, and shows its errors at the end. Runs in the main thread """
        # what counts is the state now: when this runs, the next measurement may already have started
        for widget, name in self.connected_widgets.items():
            if name not in self.changeable_settings:
                widget.setEnabled(self.measurement_has_ended)
        self.stop_pushbutton.setEnabled(not self.measurement_has_ended)
        self.start_pushbutton.setEnabled(self.measurement_has_ended)
        messages = list(self.warnings)
        if self.measurement_errors:
            messages.append('The measurement was stopped by an error:')
            messages += [''.join(traceback.format_exception_only(error)).strip() for error in self.measurement_errors]
        self.show_message('\n'.join(messages))
        if self.measurement_has_ended and self.start_time is not None:
            self.show_progress()

    def add_warning(self, text):
        """ shows text in the window until the next measurement. Can be called from any thread """
        self.warnings.append(text)
        self.state_changed.emit()

    def set_remaining_time(self, remaining_time):
        """ shows the time that the measurement still needs, in s, or math.inf. Can be called from any thread """
        self.expected_end_time = time.perf_counter() + remaining_time
        self.progress_changed.emit()

    def show_progress(self):
        """ shows the elapsed and the remaining time, also in the progress bar. Runs in the main thread """
        now = time.perf_counter()
        elapsed_time, remaining_time = now - self.start_time, max(self.expected_end_time - now, 0)
        self.elapsed_time_label.setText(format_duration(elapsed_time))
        progress = 1
        if math.isfinite(remaining_time):
            self.remaining_time_label.setText(format_duration(remaining_time))
            if remaining_time > 0:
                progress = elapsed_time / (elapsed_time + remaining_time)
        else:
            self.remaining_time_label.setText('until stopped')
            if not self.measurement_has_ended:
                self.progressBar.setRange(0, 0)     # busy indicator: there is no end to show the progress towards
                return
        self.progressBar.setRange(0, self.progress_bar_steps)
        self.progressBar.setValue(round(progress * self.progress_bar_steps))

    def stop_measurement(self):
        self.measurement_is_running = False

    def run_measurement(self):
        """ the whole measurement, from start to end. Runs in measurement_thread """
        self.channels_in_use = []
        self.start_time = time.perf_counter()
        error = None
        try:
            self.prepare_data_group()
            if self.smu is not None:
                self.prepare()
                self.save_attributes({'keithley_' + name: value for name, value in self.smu.get_settings().items()})
            self.measure()
        except BaseException as exception:
            error = exception
            raise
        finally:
            # always runs, also when the measurement is stopped by an error
            self.end_measurement(error)

    def prepare_data_group(self):
        """ creates data_group, the group of this measurement, if there is none yet, and saves all settings in it """
        settings = self.get_settings()
        description = settings.pop('description')    # saved by create_numbered_group()
        if self.data_group is None:
            self.data_group = self.datafile.create_numbered_group(self.datafile, self.measurement_type, description)
        self.save_attributes({'status': 'running', **settings})

    def save_attributes(self, attributes):
        """ attributes : dict, {name: value}, saved in the group of this measurement """
        for name, value in attributes.items():
            self.data_group.attrs.create(name, value)

    def prepare(self):
        """ prepares the smu for the measurement, before its settings are saved """

    def measure(self):
        """
        The measurement itself, written by each experiment. It saves its data in data_group. The smu channels it uses
        have to be in channels_in_use before they are turned on, here or in prepare().
        """
        raise NotImplementedError

    def wait_until(self, end_time):
        """ waits until time.perf_counter() reaches end_time, or until the measurement is stopped """
        while self.measurement_is_running:
            remaining_time = end_time - time.perf_counter()
            if remaining_time <= 0:
                return
            if remaining_time > self.check_interval:
                self.progress_changed.emit()    # a long wait: the elapsed and remaining time go on
            time.sleep(min(remaining_time, self.check_interval))

    def end_measurement(self, error):
        """
        Called at the end of every measurement, also when it was stopped by an error. Turns the outputs off and saves
        what is not saved yet. Each step is tried even if the previous one fails.

        error : BaseException or None
            exception that stopped the measurement. None if it ended normally or was stopped by the user
        """
        first_error, cleanup_errors = error, []
        for cleanup in (self.turn_outputs_off, self.save_remaining_data, self.save_status):
            try:
                cleanup(first_error)
            except Exception as exception:
                cleanup_errors.append(exception)
                first_error = first_error or exception
        self.release_smus()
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
        """
        Only the channels of this measurement. Their voltage is set to 0, so that nobody applies the last one by turning
        them on. For error see end_measurement()
        """
        if self.channels_in_use:
            try:
                self.smu.output_off(self.channels_in_use)
            except Exception as exception:
                raise RuntimeError('The outputs may still be on: {}'.format(exception)) from exception
            for ch in self.channels_in_use:
                self.smu.source_voltage(ch, 0)

    def save_remaining_data(self, error):
        """ saves the data that measure() has not saved yet. For error see end_measurement() """

    def save_status(self, error):
        """
        Saves how the measurement ended, as attribute 'status' of its group, and the error if there was one. The status
        stays 'running' if Python stops in the middle of a measurement. For error see end_measurement()
        """
        if self.data_group is not None:
            if error is not None:
                self.save_attributes({'status': 'error', 'error': ''.join(traceback.format_exception(error))})
            else:
                self.save_attributes({'status': 'completed' if self.measurement_is_running else 'stopped'})
            self.datafile.save()
            self.measurement_saved.emit(self.data_group.name)
