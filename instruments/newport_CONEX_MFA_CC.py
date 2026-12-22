# -*- coding: utf-8 -*-
"""
Created on Mon Oct 30 15:30:07 2023

@author: deankos
"""

import os
import time
from PyQt6 import QtCore, QtWidgets, uic
from nanomol.instruments.serial_instrument import serial_instrument
from nanomol.utils.interactive_ui import interactive_ui

class newport_CONEX_MFA_CC(serial_instrument):
    """
    Class for Newport CONEX MFA-CC closed loop stage-controller positioning system.
    
    Controller behaviour this class is built around, from the manual and checked on our two controllers
    (CONEX-CC 2.0.1, Dec 2026):
    - Every reply starts with the address and command in upper case, e.g. 1TP12.4999853 for 1tp. check_reply checks
      this, and query returns only the value.
    - Commands get no reply. A refused command leaves an error code, which TE reads and clears. A later error
      replaces it, and accepted commands don't clear it. So write reads TE after every command, and initialise clears
      it at connection. The texts TB gives for the codes differ from the manual's, e.g. OR when homed gives
      "D Execution not allowed in this mode".
    - TS clears the positioner errors it reports.
    - A move command sent during a move is never carried out, but not reliably refused either: of 200, 154 were
      refused (error M), 30 were ignored without an error and 16 arrived garbled (errors A or B). So a move is sent
      only when the stage isn't moving. All 400 moves sent at rest arrived exact, and every query and every ST
      (100 of 100) sent during moves was handled correctly.
    - PA? gives the target. TH gives it only at rest: during a move it gives the moving set-point, shifted at the
      start of a reversing move by the backlash compensation (BA).
    - After power-up or reboot the stage must be homed before it can move (NOT REFERENCED states), and its position
      reads 0 until then. It then stays homed while the controller is powered, whatever happens to the port or the PC.
    - A move ends (READY) when the set-point reaches the target, while the stage still lags by about 1 µm: see
      wait_for_motion.
    - The software limits can be changed only within the stored ones (0 and 25 mm on our stages, both reached without
      tripping an end-of-run switch): the controller refuses anything beyond them with error C, though the manual
      allows it.
    - Our controllers are identical (same model and firmware): only the stage identifier (ID?) tells them apart.
    """
    
    port_settings = {'baudrate': 921600,
                     'timeout': 1,
                     'xonxoff': True,
                     'write_timeout': 1 }
    write_termination = '\r\n'
    read_termination = '\r\n'
    command_reply = None
    id_query = '1VE'                  # controller model and firmware version, e.g. CONEX-CC 2.0.1
    id_reply_contains = 'CONEX-CC'
    motion_poll_interval = 0.01       # s, between state queries while waiting for a move or home search to end
    reboot_time = 1                   # s, for the controller to restart after RS (0.56 s measured)
    settle_tolerance = 0.0003         # mm, see wait_for_motion
    settle_timeout = 1                # s, see wait_for_motion
    
    # controller states and positioner errors reported by TS, from the controller documentation (TS command)
    controller_states = {'0A': 'NOT REFERENCED from RESET', '0B': 'NOT REFERENCED from HOMING',
                         '0C': 'NOT REFERENCED from CONFIGURATION', '0D': 'NOT REFERENCED from DISABLE',
                         '0E': 'NOT REFERENCED from READY', '0F': 'NOT REFERENCED from MOVING',
                         '10': 'NOT REFERENCED - NO PARAMETERS IN MEMORY', '14': 'CONFIGURATION', '1E': 'HOMING',
                         '28': 'MOVING', '32': 'READY from HOMING', '33': 'READY from MOVING',
                         '34': 'READY from DISABLE', '36': 'READY T from READY', '37': 'READY T from TRACKING',
                         '38': 'READY T from DISABLE T', '3C': 'DISABLE from READY', '3D': 'DISABLE from MOVING',
                         '3E': 'DISABLE from TRACKING', '3F': 'DISABLE from READY T', '46': 'TRACKING from READY T',
                         '47': 'TRACKING from TRACKING'}
    positioner_errors = {0x0200: '80 W output power exceeded', 0x0100: 'DC voltage too low',
                         0x0080: 'wrong ESP stage', 0x0040: 'homing time out', 0x0020: 'following error',
                         0x0010: 'short circuit detection', 0x0008: 'RMS current limit', 0x0004: 'peak current limit',
                         0x0002: 'positive end of run', 0x0001: 'negative end of run'}
    moving_states = ('MOVING', 'HOMING')
    # states a move or home search ends in when it fails
    failed_motion_states = ('NOT REFERENCED from HOMING', 'NOT REFERENCED from MOVING', 'DISABLE from MOVING')
    
    def initialise(self):
        """
        Reads the stage identifier into stage_id, e.g. MFA-CC_PN:239338_UD:23218. Clears any command error left from
        before connecting, so that write only sees errors of its own commands.
        """
        self.stage_id = self.query('1id?')
        self.query('1te')
    
    def check_reply(self, line, reply):
        """ Checks that reply starts with the address and command of line, e.g. 1TP, and returns the rest """
        echo = line[:3].upper()   # controller address 1 and the two-letter command
        if not reply.startswith(echo):
            raise RuntimeError('{} replied "{}" to "{}", which should start with "{}"'.format(self, reply, line, echo))
        return reply[len(echo):].strip()
    
    def write(self, command):
        """
        Sends a command, then reads the command error (TE), and raises an error with its explanation (TB) if the
        controller refused the command, e.g. a move beyond the software limits.
        command : str
        """
        with self.lock:
            super().write(command)
            error_code = self.query('1te')
            if error_code != '@':
                raise RuntimeError('{} refused "{}": {}'.format(self, command, self.query('1tb' + error_code)))
        
    def move_relative(self, displacement):
        """
        Moves by displacement from the target position, as PR does, but sent as a move to an absolute position: the
        controller ignores PR without an error when it would go beyond a software limit, but refuses PA with one.
        displacement : float
            Displacement in mm, positive or negative.
        """
        with self.lock:
            self.move_absolute(float(self.query('1pa?')) + displacement)
    
    def move_absolute(self, position):
        """
        Raises an error without sending the move if the stage is still moving: the controller doesn't reliably refuse
        it then (see the class docstring).
        position : float
            Target absolute position in mm.
        """
        with self.lock:
            if self.is_moving():
                raise RuntimeError('{}: still moving, move to {:.6f} not sent'.format(self, position))
            self.write('1pa{:.6f}'.format(position))
    
    @property
    def position(self):
        """ current position in mm """
        return float(self.query('1tp'))
    
    def status(self):
        """
        Reads the controller state and the positioner errors (TS). Reading clears the positioner errors.
        
        Returns
        state : str
            controller state, e.g. 'READY from MOVING', see controller_states
        errors : list of str
            positioner errors, e.g. ['following error'], see positioner_errors. Empty if there are none.
        """
        reply = self.query('1ts')
        error_bits, state_code = int(reply[:4], 16), reply[4:]
        errors = [error for bit, error in self.positioner_errors.items() if error_bits & bit]
        return self.controller_states.get(state_code, state_code), errors
    
    def is_moving(self):
        """
        Returns True while the stage moves or searches home. Raises an error if the controller reports a positioner
        error, or if a move or home search has failed (see failed_motion_states).
        """
        state, errors = self.status()
        # every positioner error is a fault: homing (type 4, on the EoR- switch) reports no end-of-run errors
        if errors or state in self.failed_motion_states:
            raise RuntimeError('{}: {}{}'.format(self, state, ''.join('; ' + error for error in errors)))
        return state in self.moving_states
    
    def wait_for_motion(self, settle=True):
        """
        Waits until the stage has stopped moving or searching home. Raises an error if the motion failed (see
        is_moving).
        The controller ends a move when its set-point reaches the target, while the stage still lags behind, by about
        1 µm on our stages, and settles to within about 0.15 µm in about 0.1 s (21 Dec 2026). So with settle, it then
        also waits until the position is within settle_tolerance of the target, for at most settle_timeout s. If the
        stage hasn't settled by then, it returns anyway: the controller keeps correcting the position, and reports a
        following error if it can't.
        settle : bool
        """
        while self.is_moving():
            time.sleep(self.motion_poll_interval)
        if settle and self.status()[0].startswith('READY'):   # a target exists only once homed
            target = float(self.query('1th'))   # at rest, the set-point is the target
            time_limit = time.monotonic() + self.settle_timeout
            while abs(self.position - target) > self.settle_tolerance and time.monotonic() < time_limit:
                time.sleep(self.motion_poll_interval)
    
    def stop(self):
        """
        Stops a move in progress, decelerating with the acceleration set in the controller (within 0.3 s). Does nothing
        if the stage isn't moving.
        """
        with self.lock:
            self.send('1st')
            self.query('1te')   # clears the error the controller records for ST when the stage isn't moving
    
    @property
    def software_limit_min(self):
        """
        Negative software limit in mm. Setting it changes the working value, which a reboot restores. It is accepted
        only when the stage is homed, and not below the stored limit.
        """
        return float(self.query('1sl?'))
    @software_limit_min.setter
    def software_limit_min(self, software_limit_min):
        self.write('1sl{:.6f}'.format(software_limit_min))
    
    @property
    def software_limit_max(self):
        """
        Positive software limit in mm. Setting it changes the working value, which a reboot restores. It is accepted
        only when the stage is homed, and not above the stored limit.
        """
        return float(self.query('1sr?'))
    @software_limit_max.setter
    def software_limit_max(self, software_limit_max):
        self.write('1sr{:.6f}'.format(software_limit_max))
    
    def home(self):
        """ Starts the home search. The controller accepts it only when the stage isn't homed (NOT REFERENCED). """
        self.write('1or')
    
    def configuration(self):
        """ list all current configuration parameters, see manual """
        with self.lock:
            self.instrument.reset_input_buffer()
            self.send('1zt')
            configuration = [self.read()]
            while configuration[-1] != '1PW0':   # the list ends with 1PW0
                configuration.append(self.read())
        return configuration
    
    def reboot(self):
        """
        Reboots the controller, equivalent to power cycling, and returns once it has restarted. The stage then needs
        homing before it can move again, and its position reads 0 until then.
        """
        with self.lock:
            self.send('1rs')   # no command error to read: the controller is restarting
            # the controller first switches the motor off (DISABLE), and restarts about 0.5 s later
            time.sleep(self.reboot_time)
            state = self.status()[0]
        if not state.startswith('NOT REFERENCED'):
            raise RuntimeError('{}: {} after reboot'.format(self, state))

class newport_CONEX_MFA_CC_ui(interactive_ui):
    """
    Window for one CONEX stage: state and position, read again and again while the window is shown, moves, stop,
    software limits, home and reboot. Buttons are enabled only when the controller would accept them, and errors are
    shown in the window.
    stage : newport_CONEX_MFA_CC
    axis_name : str
        Shown in the title, e.g. 'X'.
    """
    refresh_interval_moving = 200     # ms, between reads of state and position while the stage moves or homes
    refresh_interval_at_rest = 1000   # ms
    
    def __init__(self, stage, axis_name):
        super().__init__()
        self.stage = stage
        ui_file_path = os.path.join(os.path.dirname(__file__), 'newport_CONEX_MFA_CC.ui')
        uic.loadUi(ui_file_path, self)
        self.connect_widgets_by_name()
        self.setWindowTitle('CONEX {}'.format(axis_name))
        self.stage_groupBox.setTitle('{}: {}, {}'.format(axis_name, stage.instrument.port, stage.stage_id))
        self.move_absolute_pushButton.clicked.connect(
            lambda: self.run_stage_action(self.stage.move_absolute, self.move_absolute_position))
        self.move_relative_negative_pushButton.clicked.connect(lambda: self.move_relative(-1))
        self.move_relative_positive_pushButton.clicked.connect(lambda: self.move_relative(1))
        self.stop_pushButton.clicked.connect(lambda: self.run_stage_action(self.stage.stop))
        self.software_limit_min_doubleSpinBox.editingFinished.connect(
            lambda: self.set_software_limit('software_limit_min'))
        self.software_limit_max_doubleSpinBox.editingFinished.connect(
            lambda: self.set_software_limit('software_limit_max'))
        self.home_pushButton.clicked.connect(lambda: self.run_stage_action(self.stage.home))
        self.reboot_pushButton.clicked.connect(self.reboot)
        self.refresh_timer = QtCore.QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh)
        self.read_software_limits()
    
    def showEvent(self, event):
        """ reads state and position while the window is shown """
        super().showEvent(event)
        self.refresh()
        self.refresh_timer.start()
    
    def hideEvent(self, event):
        super().hideEvent(event)
        self.refresh_timer.stop()
    
    def refresh(self):
        """
        Shows the state and position, and enables the buttons that the controller would accept in this state.
        Positioner errors are shown as a message: reading the state clears them in the controller.
        """
        try:
            state, errors = self.stage.status()
            position = self.stage.position
        except Exception as error:
            self.show_message(str(error))
            return
        homed = not state.startswith('NOT REFERENCED')
        moving = state in self.stage.moving_states
        ready = state.startswith('READY')
        self.state_lineEdit.setText(state if homed else 'NOT HOMED')
        self.state_lineEdit.setToolTip(state)
        self.state_lineEdit.setStyleSheet('' if homed else 'color: red')
        self.position_lineEdit.setText('{:.6f}'.format(position))
        if errors:
            self.show_message('{}: {}'.format(state, '; '.join(errors)))
        for widget in (self.move_absolute_pushButton, self.move_relative_negative_pushButton,
                       self.move_relative_positive_pushButton, self.software_limit_min_doubleSpinBox,
                       self.software_limit_max_doubleSpinBox):
            widget.setEnabled(ready)
        self.stop_pushButton.setEnabled(moving)
        self.home_pushButton.setEnabled(not homed)
        self.reboot_pushButton.setEnabled(not moving)
        self.refresh_timer.setInterval(self.refresh_interval_moving if moving else self.refresh_interval_at_rest)
    
    def run_stage_action(self, action, *arguments):
        """ Calls action(*arguments), shows its error in the window if it raises one, then refreshes the window. """
        try:
            action(*arguments)
            self.message_label.clear()
        except Exception as error:
            self.show_message(str(error))
        self.refresh()
    
    def show_message(self, text):
        """
        Shows text in red under the buttons. Qt doesn't make a window taller when a word-wrapped label needs more lines,
        and squeezes the other widgets instead, so the window is made taller here by the height the label lacks.
        """
        self.message_label.setText(text)
        missing_height = self.message_label.heightForWidth(self.message_label.width()) - self.message_label.height()
        if missing_height > 0:
            window = self.window()
            window.resize(window.width(), window.height() + missing_height)
    
    def move_relative(self, direction):
        """ direction : -1 or 1 """
        if self.custom_step_checkBox.isChecked():
            step = self.move_relative_custom_step
        else:
            step = float(self.move_relative_step)
        self.run_stage_action(self.stage.move_relative, direction * step)
    
    def read_software_limits(self):
        try:
            self.software_limit_min_doubleSpinBox.setValue(self.stage.software_limit_min)
            self.software_limit_max_doubleSpinBox.setValue(self.stage.software_limit_max)
        except Exception as error:
            self.show_message(str(error))
    
    def set_software_limit(self, limit_name):
        """
        Sends a limit as soon as its box is left or Enter is pressed, so that the boxes show the limits in force: a
        separate set button could be forgotten. Then shows the limits the controller has, which are unchanged if it
        refused the new one.
        
        limit_name : str
            'software_limit_min' or 'software_limit_max'
        """
        try:
            # only when changed: the box is also left when the window loses focus, or when a move disables the box
            if getattr(self, limit_name) != getattr(self.stage, limit_name):
                setattr(self.stage, limit_name, getattr(self, limit_name))
                self.message_label.clear()
        except Exception as error:
            self.show_message(str(error))
        self.read_software_limits()
    
    def reboot(self):
        """ Asks for confirmation, then reboots the controller, which also restores the stored software limits. """
        reply = QtWidgets.QMessageBox.question(self, self.windowTitle(), 'Reboot the controller? The stage will '
                                               'need homing before it can move again.',
                                               defaultButton=QtWidgets.QMessageBox.StandardButton.No)
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self.run_stage_action(self.stage.reboot)
            self.read_software_limits()


class newport_CONEX_MFA_CC_XY_ui(QtWidgets.QWidget):
    """
    Window for the X and Y stages: two newport_CONEX_MFA_CC_ui side by side.
    stage_X, stage_Y : newport_CONEX_MFA_CC
    """
    def __init__(self, stage_X, stage_Y):
        super().__init__()
        self.stage_X_ui = newport_CONEX_MFA_CC_ui(stage_X, 'X')
        self.stage_Y_ui = newport_CONEX_MFA_CC_ui(stage_Y, 'Y')
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.stage_X_ui)
        layout.addWidget(self.stage_Y_ui)
        self.setWindowTitle('CONEX XY')
    
        
if __name__ == '__main__' :
    
    myMFACC_X = newport_CONEX_MFA_CC('COM6')
    myMFACC_Y = newport_CONEX_MFA_CC('COM5')
    
    ui_app = QtWidgets.QApplication([])
    ui = newport_CONEX_MFA_CC_XY_ui(myMFACC_X, myMFACC_Y)
    ui.show()
    ui_app.exec()