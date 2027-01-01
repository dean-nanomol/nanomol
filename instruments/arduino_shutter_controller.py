# -*- coding: utf-8 -*-
"""
Created on Tue Jul 16 16:25:23 2024

@author: deankos
"""

import os
from PyQt6 import QtWidgets, uic
from nanomol.instruments.arduino_instrument import arduino_instrument
from nanomol.utils.interactive_ui import interactive_ui

class arduino_shutter_controller(arduino_instrument):
    """
    Arduino controller for solenoid shutters, running the sketch
    nanomol/instruments/arduino/arduino_solenoid_shutter_L293D.
    
    Shutters are numbered from 1, in the order of the shutters table in the sketch. Opening or closing a shutter sends
    one 100 ms pulse through its solenoid, and returns once the pulse has ended. Connecting closes every shutter
    (*RST, see arduino_instrument).
    
    Sketch commands and queries, besides *IDN? and *RST:
    open N
        opens shutter N, replies OK
    close N
        closes shutter N, replies OK
    open? N
        1 (open) or 0 (closed), from the last open or close sent to shutter N
    """
    
    models = ('arduino_solenoid_shutter_L293D',)
    
    def open_shutter(self, shutter_number):
        """
        shutter_number : int
            shutter to open, from 1
        """
        self.write('open {:d}'.format(shutter_number))
    
    def close_shutter(self, shutter_number):
        """
        shutter_number : int
            shutter to close, from 1
        """
        self.write('close {:d}'.format(shutter_number))
    
    def shutter_is_open(self, shutter_number):
        """
        shutter_number : int
            shutter to read, from 1
        Returns
        is_open : bool
            True if the last open or close sent to the shutter was open. Nothing measures the shutter's real
            position, which a hand could have moved.
        """
        return self.query('open? {:d}'.format(shutter_number)) == '1'

class arduino_shutter_controller_ui(interactive_ui):
    
    def __init__(self, shutter_controller):
        super().__init__()
        self.shutter_controller = shutter_controller
        ui_file_path = os.path.join(os.path.dirname(__file__), 'arduino_shutter_controller.ui')
        uic.loadUi(ui_file_path, self)
        self.connect_widgets_by_name()
        self.shutter_1_open_pushButton.clicked.connect(lambda: self.open_shutter(1))
        self.shutter_1_close_pushButton.clicked.connect(lambda: self.close_shutter(1))
        self.read_state_pushButton.clicked.connect(self.read_state)
        self.read_state()
        
    def open_shutter(self, shutter_number):
        self.shutter_controller.open_shutter(shutter_number)
        self.read_state()
    
    def close_shutter(self, shutter_number):
        self.shutter_controller.close_shutter(shutter_number)
        self.read_state()
        
    def read_state(self):
        """ shows whether shutter 1 is open or closed """
        state = 'open' if self.shutter_controller.shutter_is_open(1) else 'closed'
        self.state_lineEdit.setText(state)

if __name__ == '__main__' :
    
    myShutterController = arduino_shutter_controller('COM7')
    
    ui_app = QtWidgets.QApplication([])
    ui = arduino_shutter_controller_ui(myShutterController)
    ui.show()
    ui_app.exec()