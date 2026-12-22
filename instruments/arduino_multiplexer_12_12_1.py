# -*- coding: utf-8 -*-
"""
Created on Fri Oct  9 16:12:12 2026

@author: deankos
"""

import os
import sys
from PyQt6 import QtWidgets, QtCore, uic
from nanomol.instruments.arduino_instrument import arduino_instrument
from nanomol.utils.interactive_ui import interactive_ui

class arduino_multiplexer_12_12_1(arduino_instrument):
    """
    Arduino relay multiplexer with 3 channels and 25 pins, running the sketch
    nanomol/instruments/arduino/arduino_multiplexer_12_12_1.

    Each channel is a common line, which relays connect to its pins:
        channel 1: pins 1 to 6 and 14 to 19
        channel 2: pins 8 to 13 and 20 to 25
        channel 3: pin 7
    Channel N is the common line labelled COM_MEAS_N on the multiplexer's PCB, and pins are numbered 1 to 25 as on
    the PCB. Switching a pin on connects it to its channel. Any number of pins can be on, even several of one channel.
    Connecting switches every pin off (*RST, see arduino_instrument), and so does closing.

    Sketch commands and queries, besides *IDN? and *RST:
    on N
        switches pin N on, replies OK once the relay has settled
    off N
        switches pin N off, replies OK once the relay has settled
    off all
        switches every pin off, replies OK once the relays have settled
    status?
        25 digits, the state of pins 1 to 25 in order, 1 (on) or 0 (off)
    on, off and status? reply "ERROR: all pins switched off after an expander reset" if an expander of the board was
    reset, e.g. by a dip in its supply, which raises an error here.
    """

    models = ('arduino_multiplexer_12_12_1',)
    number_of_pins = 25
    channel_pins = {1: (1, 2, 3, 4, 5, 6, 14, 15, 16, 17, 18, 19),
                    2: (8, 9, 10, 11, 12, 13, 20, 21, 22, 23, 24, 25),
                    3: (7,)}
    connected = False   # True once connecting has succeeded, see close()

    def initialise(self):
        """ Called on connecting: puts the board in its initial state, with every pin off """
        super().initialise()
        self.connected = True

    def set_pin_state(self, pin_number, state):
        """
        Turn one pin ON or OFF, leaving the other pins as they are
        pin_number : int
            pin number to address, 1 to 25
        state : int or bool
            state of the pin (0: OFF, 1: ON)
        """
        if state:
            self.write('on {:d}'.format(pin_number))
        else:
            self.write('off {:d}'.format(pin_number))

    def off_all(self):
        """
        Turn all 25 pins OFF
        """
        self.write('off all')

    def pins_on(self):
        """
        Returns
        pins_on : list of int
            the pins that are ON, in increasing order, read back from the board
        """
        states = self.query('status?')
        if len(states) != self.number_of_pins or not set(states) <= {'0', '1'}:
            raise RuntimeError('{} replied "{}" to "status?", expected {} digits 0 or 1'.format(
                self, states, self.number_of_pins))
        return [pin for pin, state in enumerate(states, start=1) if state == '1']

    def check_channel_pins(self, channel, pins):
        """
        Raises ValueError, saying what is wrong, unless channel is a channel and every pin of pins is one of its pins.
        channel : int
        pins : iterable of int
        """
        if channel not in self.channel_pins:
            raise ValueError('there is no channel {}: the channels are {}'.format(
                channel, ', '.join(str(number) for number in self.channel_pins)))
        wrong_pins = sorted(set(pins) - set(self.channel_pins[channel]))
        if len(wrong_pins) > 0:
            raise ValueError('{} {} not on channel {}, which has pins {}'.format(
                format_pins(wrong_pins), 'is' if len(wrong_pins) == 1 else 'are', channel,
                format_pin_ranges(self.channel_pins[channel])))

    def set_channel_pins(self, channel, pins):
        """
        Connect a channel to exactly the given pins. Its other pins are switched off first, so that the channel is
        never connected to a pin it should not be, even briefly (break before make). Pins already in the wanted state
        are not switched. Pins of other channels are left as they are.
        channel : int
        pins : iterable of int
            pins of channel to switch ON, none to disconnect the channel
        """
        pins = set(pins)
        self.check_channel_pins(channel, pins)
        with self.lock:
            pins_on = set(self.pins_on())
            for pin in sorted((set(self.channel_pins[channel]) & pins_on) - pins):
                self.set_pin_state(pin, False)
            for pin in sorted(pins - pins_on):
                self.set_pin_state(pin, True)

    def close(self):
        """
        Turn all pins OFF, so that no device stays connected once the program has finished, then close the port.
        serial_instrument also calls close when connecting fails, when the board may not be a multiplexer, or its *RST
        has just failed: pins are then left alone, so that the error raised is the one of connecting.
        """
        try:
            if self.connected:
                self.connected = False   # closing again only closes the port
                self.off_all()
        finally:
            super().close()


def format_pins(pins):
    """ text of a list of pins, as in plans and datafiles: [] -> 'off', [8] -> 'pin 8', [8, 9] -> 'pins 8, 9' """
    pins = sorted(pins)
    if len(pins) == 0:
        return 'off'
    return '{} {}'.format('pin' if len(pins) == 1 else 'pins', ', '.join(str(pin) for pin in pins))


def format_pin_ranges(pins):
    """ pin numbers with consecutive pins as ranges: (1, 2, 3, 14, 15) -> '1-3, 14-15', (7,) -> '7' """
    ranges = []
    for pin in sorted(pins):
        if len(ranges) > 0 and pin == ranges[-1][1] + 1:
            ranges[-1][1] = pin
        else:
            ranges.append([pin, pin])
    return ', '.join(str(first) if first == last else '{}-{}'.format(first, last) for first, last in ranges)


class arduino_multiplexer_12_12_1_ui(interactive_ui):
    """
    Window to switch the pins of the multiplexer by hand. Each row of checkboxes holds the pins of channels 1 and 2
    between which a device sits on a typical sample, e.g. pins 6 and 8. The checkboxes always show the pins that are
    ON, read back from the board after every change. With "one pin per channel" ticked, ticking a pin first switches
    the other pins of its channel off. Errors are shown in red in the window.

    In the experiment planner, the window has one setting per channel, see multiplexer_channel_setting.

    multiplexer : arduino_multiplexer_12_12_1
    """

    def __init__(self, multiplexer):
        super().__init__()
        self.multiplexer = multiplexer
        ui_file_path = os.path.join(os.path.dirname(__file__), 'arduino_multiplexer_12_12_1.ui')
        uic.loadUi(ui_file_path, self)
        # checkbox names defined in Qt Designer
        self.pin_checkboxes = {pin: self.findChild(QtWidgets.QCheckBox, 'pin_{:02d}_checkBox'.format(pin))
                               for pin in range(1, multiplexer.number_of_pins + 1)}
        self.pin_channels = {pin: channel for channel, pins in multiplexer.channel_pins.items() for pin in pins}
        for pin, checkbox in self.pin_checkboxes.items():
            # clicked, not toggled: only a click switches a pin, not the window showing the state of the board
            checkbox.clicked.connect(lambda checked, pin=pin: self.switch_pin(pin, checked))
        self.off_all_pushButton.clicked.connect(lambda: self.run_multiplexer_action(self.multiplexer.off_all))
        self.read_state_pushButton.clicked.connect(self.read_state_again)
        self.read_state()

    def switch_pin(self, pin, on):
        """
        Switches pin on or off, as its checkbox was clicked. With one pin per channel, switching a pin on first switches
        the other pins of its channel off.
        """
        if on and self.exclusive_mode_checkBox.isChecked():
            self.run_multiplexer_action(self.multiplexer.set_channel_pins, self.pin_channels[pin], [pin])
        else:
            self.run_multiplexer_action(self.multiplexer.set_pin_state, pin, on)

    def run_multiplexer_action(self, action, *arguments):
        """ Calls action(*arguments), shows its error in the window if it raises one, then shows the board's state """
        try:
            action(*arguments)
            self.message_label.clear()
        except Exception as error:
            self.show_message(str(error))
        self.read_state()

    def read_state(self):
        """ Ticks the checkboxes of the pins that are ON, as read from the board, and unticks the others """
        try:
            pins_on = self.multiplexer.pins_on()
        except Exception as error:
            self.show_message(str(error))
            return
        for pin, checkbox in self.pin_checkboxes.items():
            checkbox.setChecked(pin in pins_on)

    def read_state_again(self):
        """ for the read state button: e.g. after another program has switched pins, or after an error """
        self.message_label.clear()
        self.read_state()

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

    def channel_settings(self):
        """ settings of this window in the experiment planner: one per channel """
        return [multiplexer_channel_setting(self, channel) for channel in self.multiplexer.channel_pins]


class multiplexer_channel_setting():
    """
    Setting of the experiment planner for one channel of the multiplexer: the pins connected to it.
    Has the methods of experiment_planner.experiment_setting that the planner uses.

    The value is text, as saved in plans and datafiles: 'off', 'pin 8', or 'pins 8, 9' for several pins.
    In the planner it is a drop-down menu of off and the pins of the channel, in which several pins can be typed, e.g.
    8, 9. Values that are not pins of the channel turn the text red, with a tooltip saying why, and the planner
    does not start a plan with them.
    Setting the value connects the channel to exactly those pins, see arduino_multiplexer_12_12_1.set_channel_pins.

    window : arduino_multiplexer_12_12_1_ui
    channel : int
    """

    def __init__(self, window, channel):
        self.window = window
        self.multiplexer = window.multiplexer
        self.channel = channel
        self.name = 'channel_{}'.format(channel)
        self.label = 'channel {}'.format(channel)
        self.default = 'off'  # value for new actions, set by the planner to the current value
        channel_pins = self.multiplexer.channel_pins[channel]
        if len(channel_pins) == 1:
            self.editor_tooltip = 'off, or pin {}, the only pin of channel {}'.format(channel_pins[0], channel)
        else:
            self.editor_tooltip = ('off, one pin from the list, or several pins of channel {} separated by commas, '
                                   'e.g. {}, {}.\nChannel {} has pins {}.'.format(
                                       channel, channel_pins[0], channel_pins[1], channel,
                                       format_pin_ranges(channel_pins)))

    def parse(self, value):
        """
        value : str
            'off', 'pin 8', 'pins 8, 9', or only the numbers, e.g. '8, 9' or '8 9'

        Returns
        pins : list of int
            in increasing order. Raises ValueError, saying what is wrong, if value is not off or pins of the channel.
        """
        text = value.strip().lower()
        if text in ('off', ''):
            return []
        for prefix in ('pins', 'pin'):
            if text.startswith(prefix):
                text = text[len(prefix):]
                break
        numbers = text.replace(',', ' ').split()
        if len(numbers) == 0 or not all(number.isdecimal() for number in numbers):
            raise ValueError('"{}" is not off or pin numbers, e.g. off, 8, or 8, 9'.format(value))
        pins = sorted(set(int(number) for number in numbers))
        self.multiplexer.check_channel_pins(self.channel, pins)
        return pins

    def problem(self, value):
        """ Returns what is wrong with value, or None if it is a valid value """
        try:
            self.parse(value)
        except ValueError as error:
            return str(error)
        return None

    def get_value(self):
        """ the pins of the channel that are ON, read from the board """
        pins_on = set(self.multiplexer.pins_on())
        return format_pins(pins_on & set(self.multiplexer.channel_pins[self.channel]))

    def set_value(self, value):
        """ connects the channel to exactly the pins of value, then shows the new state in the window """
        try:
            self.multiplexer.set_channel_pins(self.channel, self.parse(value))
        finally:
            self.window.read_state()

    def create_editor(self):
        """ drop-down menu of off and every pin of the channel, in which several pins can be typed """
        editor = QtWidgets.QComboBox()
        editor.setEditable(True)
        editor.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)  # Enter must not add the text as a new item
        editor.setCompleter(None)  # completing e.g. 1 to 'pin 1' would get in the way of typing several pins
        editor.addItems(['off'] + [format_pins([pin]) for pin in self.multiplexer.channel_pins[self.channel]])
        editor.setMaxVisibleItems(editor.count())
        editor.setMinimumWidth(editor.fontMetrics().horizontalAdvance('pins 14, 15, 16') + 40)
        editor.setToolTip(self.editor_tooltip)
        # do not change values by accident when scrolling the table with the mouse wheel, as for the other settings
        editor.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        editor.wheelEvent = lambda event: event.ignore()
        editor.currentTextChanged.connect(lambda text: self.mark_editor(editor, show_problem=False))
        editor.lineEdit().editingFinished.connect(lambda: self.mark_editor(editor, show_problem=True))
        self.write_editor(editor, self.default)
        return editor

    def mark_editor(self, editor, show_problem):
        """
        Shows whether the editor holds a valid value: valid text is written in the standard form, e.g. 8,9 becomes
        pins 8, 9, and invalid text turns red, with a tooltip saying why.
        show_problem : bool
            show the tooltip at once and turn the text red, when the user has finished typing. While typing, text
            only turns back to black once it is valid.
        """
        value = editor.currentText()
        problem = self.problem(value)
        if problem is None:
            editor.lineEdit().setStyleSheet('')
            editor.setToolTip(self.editor_tooltip)
            if show_problem and value != format_pins(self.parse(value)):
                editor.setEditText(format_pins(self.parse(value)))
        elif show_problem:
            editor.lineEdit().setStyleSheet('color: red')
            editor.setToolTip('{}\n\n{}'.format(problem, self.editor_tooltip))
            QtWidgets.QToolTip.showText(editor.mapToGlobal(QtCore.QPoint(0, editor.height())), problem, editor)

    def read_editor(self, editor):
        return editor.currentText()

    def write_editor(self, editor, value):
        """ returns False if value is not valid for this setting, and leaves the editor unchanged """
        if not isinstance(value, str) or self.problem(value) is not None:
            return False
        editor.setEditText(format_pins(self.parse(value)))
        return True


if __name__ == "__main__":
    multiplexer = arduino_multiplexer_12_12_1('COM10')

    app = QtWidgets.QApplication(sys.argv)
    window = arduino_multiplexer_12_12_1_ui(multiplexer)
    window.show()
    app.exec()

    multiplexer.close()
