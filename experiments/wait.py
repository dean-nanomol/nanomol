# -*- coding: utf-8 -*-
"""
Created on Wed Dec  2 11:30:00 2026

@author: deankos
"""

import math
import time
from PyQt6.QtCore import pyqtSignal
from nanomol.experiments.experiment import experiment

def format_duration(seconds):
    """ duration in s as hours, minutes and seconds, e.g. 3725.3 -> '1 h 02 min 05.3 s', 65 -> '1 min 05.0 s' """
    minutes, seconds = divmod(round(seconds, 1), 60)
    hours, minutes = divmod(int(minutes), 60)
    if hours > 0:
        return '{} h {:02d} min {:04.1f} s'.format(hours, minutes, seconds)
    if minutes > 0:
        return '{} min {:04.1f} s'.format(minutes, seconds)
    return '{:.1f} s'.format(seconds)

class wait(experiment):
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

    ui_file = 'wait.ui'
    measurement_type = 'wait'
    changeable_settings = ('wait_time',)

    # s, how often a running wait checks whether it was stopped or its wait time was changed
    check_interval = 0.05
    # number of steps of the progress bar, finer than the 1% shown in its text, so that it advances smoothly
    progress_bar_steps = 1000

    # widgets can only be modified from the main thread, the wait thread requests it with this signal
    update_progress_signal = pyqtSignal(float, bool)

    def __init__(self, datafile):
        super().__init__(smu=None, datafile=datafile)
        self.update_progress_signal.connect(self.update_progress)

    def measure(self):
        # monotonic clock: not affected by a clock adjustment during a long wait
        wait_start_time = time.monotonic()
        while self.measurement_is_running:
            elapsed_wait_time = time.monotonic() - wait_start_time
            self.update_progress_signal.emit(elapsed_wait_time, True)
            remaining_wait_time = self.get_remaining_wait_time(elapsed_wait_time)
            if remaining_wait_time <= 0:
                break
            # sleep in short steps, to react quickly to the stop button and to changes of the wait time
            time.sleep(min(remaining_wait_time, self.check_interval))
        actual_wait_time = time.monotonic() - wait_start_time
        self.update_progress_signal.emit(actual_wait_time, False)
        # wait time set at the end of the wait, if it was changed while waiting
        self.data_group.attrs.modify('wait_time', self.wait_time)
        self.data_group.attrs.create('actual_wait_time', actual_wait_time)
        self.data_group.file.flush()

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


if __name__ == '__main__' :

    from PyQt6 import QtWidgets
    from nanomol.utils.hdf5_datafile import hdf5_datafile
    from nanomol.utils.hdf5_viewer import hdf5_viewer

    datafile = hdf5_datafile(mode='x')

    experiment_app = QtWidgets.QApplication([])

    experiment = wait(datafile)
    datafile_viewer = hdf5_viewer(datafile)
    experiment.show()
    datafile_viewer.show()

    experiment_app.exec()
