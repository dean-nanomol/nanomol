# -*- coding: utf-8 -*-
"""
Created on Tue Sep  5 16:48:53 2023

@author: deankos
"""

from PyQt6 import QtWidgets
from nanomol.instruments.keithley_2600A import keithley_2600A, keithley_2600A_ui
from nanomol.utils.hdf5_datafile import hdf5_datafile
from nanomol.utils.hdf5_viewer import hdf5_viewer
from nanomol.experiments.transistor_transfer import transistor_transfer
from nanomol.experiments.transistor_output import transistor_output
from nanomol.experiments.current_vs_time import current_vs_time

datafile = hdf5_datafile(mode='x')
smu = keithley_2600A('USB0::0x05E6::0x2612::4651966::INSTR')

experiment_app = QtWidgets.QApplication([])

smu_ui = keithley_2600A_ui(smu)
datafile_viewer_ui = hdf5_viewer(datafile)
transfer_ui = transistor_transfer(smu, datafile)
output_ui = transistor_output(smu, datafile)
current_vs_time_ui = current_vs_time(datafile, smu)

smu_ui.show()
datafile_viewer_ui.show()
transfer_ui.show()
output_ui.show()
current_vs_time_ui.show()

experiment_app.exec()