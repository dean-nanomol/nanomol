# -*- coding: utf-8 -*-
"""
Created on Tue May 21 17:12:59 2024

@author: deankos
"""

from nanomol.experiments.transistor_curves import transistor_curves


class transistor_output(transistor_curves):
    """ Window to measure output curves: the currents against V_DS, for each V_GS. """

    ui_file = 'transistor_output.ui'
    measurement_type = 'output'
    sweep_label, curve_label = 'GS', 'DS'

    def end_curve(self):
        """ turns the drain off. The gate stays on until the next curve """
        self.smu.output_off(self.curve_channel)


if __name__ == '__main__' :
    
    from PyQt6 import QtWidgets
    from nanomol.instruments.keithley_2600 import keithley_2600, keithley_2600_ui
    from nanomol.utils.hdf5_datafile import hdf5_datafile
    from nanomol.utils.hdf5_viewer import hdf5_viewer
    
    datafile = hdf5_datafile(mode='x')
    smu = keithley_2600('USB0::0x05E6::0x2604::4101847::INSTR')
    
    experiment_app = QtWidgets.QApplication([])
    
    experiment = transistor_output(smu, datafile=datafile)
    datafile_viewer = hdf5_viewer(datafile)
    smu_ui = keithley_2600_ui(smu)
    experiment.show()
    smu_ui.show()
    datafile_viewer.show()
    
    experiment_app.exec()
