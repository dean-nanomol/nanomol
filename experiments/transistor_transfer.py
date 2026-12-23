# -*- coding: utf-8 -*-
"""
Created on Mon May 13 17:16:24 2024

@author: deankos
"""

from nanomol.experiments.transistor_curves import transistor_curves


class transistor_transfer(transistor_curves):
    """ Window to measure transfer curves: the currents against V_GS, for each V_DS. """

    ui_file = 'transistor_transfer.ui'
    measurement_type = 'transfer'
    sweep_label, curve_label = 'DS', 'GS'

    def __init__(self, smu, datafile, recorded_instruments=None):
        """ see transistor_experiment """
        super().__init__(smu, datafile, recorded_instruments)
        self.log_scale_checkBox.toggled.connect(self.live_plot.set_log_scale)


if __name__ == '__main__' :
    
    from PyQt6 import QtWidgets
    from nanomol.instruments.keithley_2600 import keithley_2600, keithley_2600_ui
    from nanomol.utils.hdf5_datafile import hdf5_datafile
    from nanomol.utils.hdf5_viewer import hdf5_viewer
    
    datafile = hdf5_datafile(mode='x')
    smu = keithley_2600('USB0::0x05E6::0x2604::4101847::INSTR')
    
    experiment_app = QtWidgets.QApplication([])
    
    experiment = transistor_transfer(smu, datafile=datafile)
    datafile_viewer = hdf5_viewer(datafile)
    smu_ui = keithley_2600_ui(smu)
    experiment.show()
    smu_ui.show()
    datafile_viewer.show()
    
    experiment_app.exec()
