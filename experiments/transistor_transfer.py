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

    def __init__(self, smu, datafile=None):
        super().__init__(smu, datafile)
        self.log_scale_checkBox.toggled.connect(self.live_plot.set_log_scale)

    def end_curve(self):
        """ turns both channels off, or sets them to 0 V, as chosen in "idle behaviour" """
        if self.idle_smu_off_radioButton.isChecked():
            self.smu.output_off(self.channels_in_use)
        else:
            for ch in self.channels_in_use:
                self.smu.source_voltage(ch, 0)
                self.smu.output_on(ch)

    def turn_outputs_off(self, error):
        """ as after each curve, but always off after an error """
        if error is None:
            self.end_curve()
        else:
            super().turn_outputs_off(error)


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
