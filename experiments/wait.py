# -*- coding: utf-8 -*-
"""
Created on Wed Dec  2 11:30:00 2026

@author: deankos
"""

import math
import time
from nanomol.experiments.experiment import experiment


class wait(experiment):
    """
    Wait for a set time without doing anything, e.g. to let a sample rest between measurements.
    Set the wait time to -1 to wait until stopped manually.
    The wait time can be changed while waiting: if the new wait time has already elapsed the wait ends,
    otherwise it continues until the new wait time. The spinbox applies a typed value only when enter is
    pressed or the spinbox loses focus, so that a value being typed does not end the wait too early.
    Each wait saves a data group with no datasets: description, start timestamp, wait time set
    and actual wait time are saved as its attributes.
    """

    ui_file = 'wait.ui'
    measurement_type = 'wait'
    changeable_settings = ('wait_time',)

    def __init__(self, datafile):
        super().__init__(smu=None, datafile=datafile)

    def measure(self):
        while self.measurement_is_running:
            # read the wait time only once, as it can be changed from the main thread at any moment
            wait_time = self.wait_time
            remaining_time = math.inf if wait_time < 0 else self.start_time + wait_time - time.perf_counter()
            self.set_remaining_time(remaining_time)
            if remaining_time <= 0:
                break
            # sleep in short steps, to react quickly to the stop button and to changes of the wait time
            time.sleep(min(remaining_time, self.check_interval))
        # wait time set at the end of the wait, if it was changed while waiting
        self.data_group.attrs.modify('wait_time', self.wait_time)
        self.data_group.attrs.create('actual_wait_time', time.perf_counter() - self.start_time)
        self.data_group.file.flush()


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
