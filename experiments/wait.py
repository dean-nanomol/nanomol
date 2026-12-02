# -*- coding: utf-8 -*-
"""
Created on Wed Dec  2 11:30:00 2026

@author: deankos
"""

import math
import threading
import time
import os
from PyQt6 import QtWidgets, uic
from PyQt6.QtCore import pyqtSignal
from nanomol.utils.interactive_ui import interactive_ui
from nanomol.utils.hdf5_datafile import hdf5_datafile
from nanomol.utils.hdf5_viewer import hdf5_viewer

def format_duration(seconds):
    """ duration in s as hours, minutes and seconds, e.g. 3725.3 -> '1 h 02 min 05.3 s', 65 -> '1 min 05.0 s' """
    minutes, seconds = divmod(round(seconds, 1), 60)
    hours, minutes = divmod(int(minutes), 60)
    if hours > 0:
        return '{} h {:02d} min {:04.1f} s'.format(hours, minutes, seconds)
    if minutes > 0:
        return '{} min {:04.1f} s'.format(minutes, seconds)
    return '{:.1f} s'.format(seconds)

class wait(interactive_ui):
    """
    Wait for a set time without doing anything, e.g. to let a sample rest between measurements.
    Set the wait time to -1 to wait until stopped manually.
    The wait time can be changed while waiting: if the new wait time has already elapsed the wait ends,
    otherwise it continues until the new wait time. The spinbox applies a typed value only when enter is
    pressed or the spinbox loses focus, so that a value being typed does not end the wait too early.
    The progress bar and the elapsed and remaining time show how far the wait has got.
    Each wait saves a data group with no datasets: description, start timestamp, wait time set
    and actual wait time are saved as its attributes.
    """

    # s, how often a running wait checks whether it was stopped or its wait time was changed
    check_interval = 0.05
    # number of steps of the progress bar, finer than the 1% shown in its text, so that it advances smoothly
    progress_bar_steps = 1000

    # widgets can only be modified from the main thread, the wait thread requests it with this signal
    update_progress_signal = pyqtSignal(float, bool)

    def __init__(self, datafile):
        super().__init__()
        self.datafile = datafile
        ui_file_path = os.path.join(os.path.dirname(__file__), 'wait.ui')
        uic.loadUi(ui_file_path, self)
        self.connect_widgets_by_name()
        self.start_pushbutton.clicked.connect(self.start_measurement)
        self.stop_pushbutton.clicked.connect(self.stop_measurement)
        self.update_progress_signal.connect(self.update_progress)
        self.measurement_is_running = False

    def start_measurement(self, *args, datafile=None, path=None):
        """
        datafile : hdf5 datafile [optional, default=None]
            hdf5 data file where the wait group will be saved. Useful when calling externally.
            If passed must also pass path. If not passed defaults to the datafile given at object creation.

        path : str [optional, default=None]
            Path to hdf5 group within passed datafile where the wait group is to be saved.
            Usually generated within calling environment using hdf5_group.name
            If not passed defaults to saving in root group of the default datafile.
        """
        # *args captures unnecessary arguments passed by qt buttons
        if self.measurement_is_running:  # do nothing if already waiting
            return
        if datafile is not None:
            self.data_path = datafile[path]
        else:
            self.data_path = self.datafile
        self.measurement_is_running = True
        self.measurement_thread = threading.Thread(target=self.run_measurement)
        self.measurement_thread.start()

    def stop_measurement(self):
        self.measurement_is_running = False

    def run_measurement(self):
        self.timestamp = self.datafile.timestamp()
        # monotonic clock: not affected by a clock adjustment during a long wait
        wait_start_time = time.monotonic()
        try:
            while self.measurement_is_running:
                elapsed_wait_time = time.monotonic() - wait_start_time
                self.update_progress_signal.emit(elapsed_wait_time, True)
                remaining_wait_time = self.get_remaining_wait_time(elapsed_wait_time)
                if remaining_wait_time <= 0:
                    break
                # sleep in short steps, to react quickly to the stop button and to changes of the wait time
                time.sleep(min(remaining_wait_time, self.check_interval))
            self.actual_wait_time = time.monotonic() - wait_start_time
            self.update_progress_signal.emit(self.actual_wait_time, False)
            self.save_data()
        finally:
            # always runs, also when saving fails, so that a new wait can be started
            self.measurement_is_running = False

    def get_remaining_wait_time(self, elapsed_wait_time):
        """
        elapsed_wait_time : float
            time in s since the start of the wait

        Returns
        remaining_wait_time : float
            time left to wait in s, according to the wait time set now: zero or negative if the wait is over,
            infinite if waiting until stopped manually
        """
        # read the wait time only once, as it can be changed from the main thread at any moment
        wait_time = self.wait_time
        if wait_time < 0:
            return math.inf
        return wait_time - elapsed_wait_time

    def update_progress(self, elapsed_wait_time, wait_is_running):
        """
        Show the elapsed and remaining time and the progress of the wait. Called through update_progress_signal.

        elapsed_wait_time : float
            time in s since the start of the wait
        wait_is_running : bool
            False for the last update, at the end of the wait
        """
        self.elapsed_time_label.setText(format_duration(elapsed_wait_time))
        remaining_wait_time = self.get_remaining_wait_time(elapsed_wait_time)
        if math.isinf(remaining_wait_time):
            self.remaining_time_label.setText('until stopped')
            if wait_is_running:
                # busy indicator: a wait until stopped has no end to show the progress towards
                self.wait_progressBar.setRange(0, 0)
                return
            progress = 1
        elif remaining_wait_time > 0:
            self.remaining_time_label.setText(format_duration(remaining_wait_time))
            # elapsed plus remaining is the wait time set, from the same read of it as remaining_wait_time
            progress = elapsed_wait_time / (elapsed_wait_time + remaining_wait_time)
        else:
            self.remaining_time_label.setText(format_duration(0))
            progress = 1
        self.wait_progressBar.setRange(0, self.progress_bar_steps)
        self.wait_progressBar.setValue(round(progress * self.progress_bar_steps))

    def save_data(self):
        """ write the wait to the hdf5 datafile, as a group with attributes only """
        active_group = self.datafile.get_unique_group_name(self.data_path, basename=self.description, max_N=100)
        self.active_group = self.data_path.create_group(active_group)
        self.active_group.attrs.create('description', self.description)
        self.active_group.attrs.create('timestamp', self.timestamp)
        # wait time set at the end of the wait, if it was changed while waiting
        self.active_group.attrs.create('wait_time', self.wait_time)
        self.active_group.attrs.create('actual_wait_time', self.actual_wait_time)
        self.data_path.file.flush()

if __name__ == '__main__' :

    datafile = hdf5_datafile(mode='x')

    experiment_app = QtWidgets.QApplication([])

    experiment = wait(datafile)
    datafile_viewer = hdf5_viewer(datafile)
    experiment.show()
    datafile_viewer.show()

    experiment_app.exec()
