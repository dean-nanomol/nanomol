# -*- coding: utf-8 -*-
"""
Experiment planner: make a list of measurements and run them one after the other.

The plan is a table of groups. Each group holds one or more actions (measurements), each with its
own settings, and can be repeated a number of times. Groups are run from top to bottom.

The planner does not measure anything itself. Each action type is one of the existing windows
(transistor_transfer, transistor_output, current_vs_time, wait, keithley_2600_ui, ...). There are two kinds
of actions:
    - measurement actions, in the windows of experiments: the planner copies the settings of the table row into
      the window, starts the measurement, and moves on to the next action when the window says that it has ended.
    - settings actions, in the windows of instruments: the planner copies the settings into the window, which
      sends them to the instrument as when a user changes its widgets, then moves on to the next action.
Before a plan starts, its settings are tried in the windows without measuring, see check_plan().

To make a new window available in the planner, pass it in the experiments dictionary when creating the planner.
The window of an experiment has to be a subclass of experiment, and that of an instrument a subclass of
interactive_ui that shows its errors in message_label. The settings are the widgets that connect_widgets_by_name()
finds, in the same order as in the window. If a window needs something else, it goes in settings_hints below.
"""

import json
import math
import os
import re
import time
import traceback
from PyQt6 import QtWidgets
from PyQt6.QtCore import Qt, QTimer, QRect, QSize, QPoint
from PyQt6.QtGui import QFont, QPalette

# Labels in the table of the settings whose name is not enough, for example because it needs a unit
setting_labels = {
    'V_DS': 'V_DS [V]', 'V_DS_min': 'V_DS min [V]', 'V_DS_max': 'V_DS max [V]', 'V_DS_step': 'V_DS step [V]',
    'V_GS': 'V_GS [V]', 'V_GS_min': 'V_GS min [V]', 'V_GS_max': 'V_GS max [V]', 'V_GS_step': 'V_GS step [V]',
    'N_measurements': 'number of measurements',
    'wait_before_first_point': 'wait before first point [s]',
    'time_per_point': 'time per point [s]',
    'wait_before_reading': 'wait before reading [s]',
    'delay_between_curves': 'delay between curves [s]',
    'duration': 'duration [s] (-1: until skipped)',
    'wait_time': 'wait time [s] (-1: until skipped)',
    'pulse_on_time': 'pulse time ON [s]',
    'pulse_off_time': 'pulse time OFF [s]',
    'constant_current_mA': 'constant current [mA]',
    'constant_voltage': 'constant voltage [V]',
    'voltage_limit': 'voltage limit [V]',
    'current_limit_mA': 'current limit [mA]',
    }

# What some windows need, by class name.
# defaults : setting name -> value for a new action, instead of the value in the window when the planner is created.
# order : settings that go first, in the table and when they are sent. The others follow, in the order of the window.
# settings : function(window) returning the list of settings, instead of those of connect_widgets_by_name(). Each
#            setting needs the methods of experiment_setting, e.g. multiplexer_channel_setting in the multiplexer module.
# try_first : True for the window of an instrument whose settings are also sent and restored in check_plan(). Only for
#             settings that do nothing to the sample, unlike the pins of a multiplexer.
# at_the_end : setting name -> value that is sent at the end of each plan that used the window, however it ended, as
#              nobody may be there then, and Python doesn't turn anything off if its console is just closed later.
voltage_loops = ['V_DS_min', 'V_DS_max', 'V_DS_step', 'V_GS_min', 'V_GS_max', 'V_GS_step']
settings_hints = {
    'transistor_transfer': {'order': voltage_loops},
    'transistor_output': {'order': voltage_loops},
    # in its window the default duration is -1, which measures until stopped
    'current_vs_time': {'defaults': {'duration': 60.0}},
    'keithley_2600_ui': {'settings': lambda window: keithley_settings(window), 'try_first': True},
    # the ranges first, as they limit the current. The light goes last, so that it is switched on with its new current
    'keithley_2600_LED_driver_ui': {'order': [
        'voltage_range', 'current_range', 'voltage_limit', 'current_limit_mA', 'source', 'constant_current_mA',
        'constant_voltage', 'pulse_on_time', 'pulse_off_time'], 'at_the_end': {'light': 'off'}},
    'arduino_multiplexer_12_12_1_ui': {'settings': lambda window: window.channel_settings()},
    }


class experiment_setting():
    """
    One setting of a window. Reads and writes its value in the window, and creates editors for it in the planner table.
    """

    def __init__(self, window, attribute, name_prefix='', label_prefix=''):
        """
        window : interactive_ui
        attribute : str
            name of the setting in the window, see interactive_ui.connect_widgets_by_name()
        name_prefix, label_prefix : str, optional
            to tell apart settings that have the same name in several parts of a window
        """
        self.window = window
        self.attribute = attribute
        self.name = name_prefix + attribute
        self.label = label_prefix + setting_labels.get(attribute, default_label(attribute))
        # more than one only for radio buttons
        self.widgets = [widget for widget, name in window.connected_widgets.items() if name == attribute]
        self.default = None     # value for new actions, set in get_experiment_settings()

    def get_value(self):
        """ the current value in the window """
        return getattr(self.window, self.attribute)

    def set_value(self, value):
        """ writes a value in the window, as if the user had changed it. Raises an error if the window changes it """
        widget = self.widgets[0]
        if isinstance(widget, QtWidgets.QRadioButton):
            for radiobutton in self.widgets:
                radiobutton.setChecked(self.window.radiobutton_value(radiobutton) == value)
        elif isinstance(widget, QtWidgets.QComboBox):
            widget.setCurrentText(value)
        elif isinstance(widget, QtWidgets.QLineEdit):
            widget.setText(value)
        else:
            widget.setValue(value)
        check_accepted(value, self.get_value())

    def options(self):
        """ {value: text shown in the window} of radio buttons and drop-down menus, empty for other widgets """
        widget = self.widgets[0]
        if isinstance(widget, QtWidgets.QRadioButton):
            return {self.window.radiobutton_value(radiobutton): radiobutton.text() for radiobutton in self.widgets}
        if isinstance(widget, QtWidgets.QComboBox):
            return {widget.itemText(index): widget.itemText(index) for index in range(widget.count())}
        return {}

    def create_editor(self):
        """
        Returns
        editor : QWidget
            new widget to edit this setting in the planner table, with the same limits and options as in the window
        """
        widget = self.widgets[0]
        options = self.options()
        if options:
            editor = QtWidgets.QComboBox()
            for value, text in options.items():
                editor.addItem(text, value)
        elif isinstance(widget, QtWidgets.QLineEdit):
            editor = QtWidgets.QLineEdit()
            editor.setFixedWidth(130)
        else:
            editor = type(widget)()     # QSpinBox or QDoubleSpinBox
            for name in ('decimals', 'minimum', 'maximum', 'singleStep'):
                editor.setProperty(name, widget.property(name))
        editor.setToolTip(widget.toolTip())
        ignore_mouse_wheel(editor)
        self.write_editor(editor, self.default)
        return editor

    def problem(self, value):
        """
        Returns what is wrong with value, or None if this setting accepts it. Always None here: these editors only
        hold values that the widget in the window accepts too. Settings whose editor takes any text, e.g.
        multiplexer_channel_setting, say here what is wrong with it.
        """
        return None

    def read_editor(self, editor):
        if isinstance(editor, QtWidgets.QComboBox):
            return editor.currentData()
        if isinstance(editor, QtWidgets.QLineEdit):
            return editor.text()
        return editor.value()

    def write_editor(self, editor, value):
        """ raises an error if value is not possible. The editor then has the closest value, or keeps the one it had """
        if isinstance(editor, QtWidgets.QComboBox):
            index = editor.findData(value)
            if index < 0:
                raise ValueError('{} is not one of its options'.format(value))
            editor.setCurrentIndex(index)
        elif isinstance(editor, QtWidgets.QLineEdit):
            editor.setText(value)
        else:
            editor.setValue(value)
        check_accepted(value, self.read_editor(editor))


class keithley_current_limit_setting(experiment_setting):
    """ The current limit in µA, as one setting. In the window of the Keithley it is a number and its unit """

    def __init__(self, window, name_prefix='', label_prefix=''):
        super().__init__(window, 'current_limit', name_prefix, label_prefix)
        self.name += '_uA'
        self.label += ' [µA]'

    def get_value(self):
        return self.window.currents['current_limit'] * 1e6

    def set_value(self, value):
        self.window.current_limit_unit_comboBox.setCurrentText('µA')
        super().set_value(value)

    def create_editor(self):
        editor = super().create_editor()
        editor.setMaximum(max(self.window.keithley.current_ranges) * 1e6)
        return editor


def check_accepted(value, accepted_value):
    """ raises an error if a widget that was given value has another one now, e.g. its maximum """
    if isinstance(accepted_value, (int, float)):
        is_accepted = math.isclose(value, accepted_value, rel_tol=1e-5, abs_tol=1e-9)
    else:
        is_accepted = value == accepted_value
    if not is_accepted:
        raise ValueError('{} is not possible, changed to {}'.format(value, accepted_value))


def ignore_mouse_wheel(editor):
    """ so that values don't change by accident when scrolling the table """
    editor.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    editor.wheelEvent = lambda event: event.ignore()


def format_clock_time(timestamp):
    """ time of day of timestamp (from time.time()), with the date if it is not today """
    local_time = time.localtime(timestamp)
    if time.strftime('%Y-%m-%d', local_time) == time.strftime('%Y-%m-%d'):
        return time.strftime('%H:%M', local_time)
    return time.strftime('%a %d %b %H:%M', local_time)


def is_measurement_action(window):
    """ measurement actions start a measurement, all other actions only change settings """
    return hasattr(window, 'start_measurement')


def get_experiment_settings(window):
    """ returns the settings of a window that the planner shows, as a list of experiment_setting """
    hints = settings_hints.get(type(window).__name__, {})
    if 'settings' in hints:
        settings = hints['settings'](window)
    else:
        names = dict.fromkeys([*hints.get('order', []), *window.connected_widgets.values()])    # each only once
        settings = [experiment_setting(window, name) for name in names]
    for setting in settings:
        setting.default = hints.get('defaults', {}).get(setting.name, setting.get_value())
    return settings


def keithley_settings(window):
    """
    Settings of the Keithley window for each channel, only those with an effect on a voltage source, as in all
    measurements of the planner.

    window : keithley_2600_ui

    Returns
    settings : list of experiment_setting
    """
    settings = []
    for ch, channel_ui in window.channel_uis.items():
        prefixes = ch + '_', ch.upper() + ': '
        settings += [experiment_setting(channel_ui, 'voltage_source_range', *prefixes),
                     keithley_current_limit_setting(channel_ui, *prefixes),
                     experiment_setting(channel_ui, 'current_measure_range', *prefixes),
                     experiment_setting(channel_ui, 'nplc', *prefixes)]
    return settings


def default_label(name):
    """ delay_between_curves -> 'delay between curves', V_GS_min -> 'V_GS min' """
    label = name.replace('_', ' ')
    return re.sub(r'\b([VI]) (?=[A-Z])', r'\1_', label)


class flow_layout(QtWidgets.QLayout):
    """
    Layout placing widgets from left to right, continuing on a new line when the width is filled.
    Used for the action settings, so that actions with many settings do not need horizontal scrolling.
    """

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self.items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        if 0 <= index < len(self.items):
            return self.items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self.items):
            return self.items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange_items(QRect(0, 0, width, 0), move_items=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange_items(rect, move_items=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self.items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def arrange_items(self, rect, move_items):
        """ place items line by line within rect, return the total height needed """
        margins = self.contentsMargins()
        x0 = rect.x() + margins.left()
        x_max = rect.right() - margins.right()
        x, y = x0, rect.y() + margins.top()
        line_height = 0
        for item in self.items:
            item_size = item.sizeHint()
            if x + item_size.width() > x_max and line_height > 0:
                # item does not fit, start a new line
                x = x0
                y += line_height + self.spacing()
                line_height = 0
            if move_items:
                item.setGeometry(QRect(QPoint(x, y), item_size))
            x += item_size.width() + self.spacing()
            line_height = max(line_height, item_size.height())
        return y + line_height - rect.y() + margins.bottom()


class action_row(QtWidgets.QFrame):
    """
    One line of the plan: an action (type of measurement) selected from a drop-down menu, and its settings.
    """

    def __init__(self, planner, action=None):
        """
        planner : experiment_planner
        action : dict, optional
            action as returned by get_action(), to create the row with a given action type and settings
        """
        super().__init__()
        self.planner = planner
        self.setObjectName('action_row')
        self.editors = {}  # setting name : (experiment_setting, editor widget)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        # action cell, with drop-down menu and buttons to move, copy and remove the row
        action_cell = QtWidgets.QFrame()
        action_cell.setObjectName('table_cell')
        action_cell.setFixedWidth(experiment_planner.action_column_width)
        action_cell_layout = QtWidgets.QVBoxLayout(action_cell)
        action_cell_layout.setContentsMargins(6, 6, 6, 6)
        action_cell_layout.setSpacing(4)
        self.action_comboBox = QtWidgets.QComboBox()
        self.action_comboBox.addItems(self.planner.experiments.keys())
        ignore_mouse_wheel(self.action_comboBox)
        action_cell_layout.addWidget(self.action_comboBox)
        buttons_layout = QtWidgets.QHBoxLayout()
        buttons_layout.setSpacing(2)
        for text, tooltip, function in [('▲', 'move action up', lambda: self.planner.move_action(self, -1)),
                                        ('▼', 'move action down', lambda: self.planner.move_action(self, 1)),
                                        ('copy', 'add a copy of this action below', lambda: self.planner.copy_action(self)),
                                        ('✕', 'remove action', lambda: self.planner.remove_action(self))]:
            button = QtWidgets.QToolButton()
            button.setText(text)
            button.setToolTip(tooltip)
            button.clicked.connect(function)
            buttons_layout.addWidget(button)
        buttons_layout.addStretch()
        action_cell_layout.addLayout(buttons_layout)
        action_cell_layout.addStretch()
        layout.addWidget(action_cell)
        # settings cell, filled with the settings of the selected action
        self.settings_cell = QtWidgets.QFrame()
        self.settings_cell.setObjectName('table_cell')
        self.settings_layout = flow_layout(self.settings_cell, spacing=8)
        self.settings_layout.setContentsMargins(6, 4, 6, 6)
        layout.addWidget(self.settings_cell, stretch=1)
        self.problems = []      # see set_action()
        if action is not None:
            self.problems = self.set_action(action)
        else:
            self.setup_settings()
        self.action_comboBox.currentTextChanged.connect(self.setup_settings)

    def setup_settings(self):
        """ show the settings of the currently selected action, with default values """
        while self.settings_layout.count() > 0:
            setting_widget = self.settings_layout.takeAt(0).widget()
            setting_widget.setParent(None)
            setting_widget.deleteLater()
        self.editors = {}
        label_font = QFont(self.font())
        label_font.setPointSizeF(label_font.pointSizeF() * 0.85)
        # button to copy the settings from the window of the action, with an empty label to align it with the editors
        load_widget = QtWidgets.QWidget()
        load_layout = QtWidgets.QVBoxLayout(load_widget)
        load_layout.setContentsMargins(0, 0, 0, 0)
        load_layout.setSpacing(1)
        load_label = QtWidgets.QLabel(' ')
        load_label.setFont(label_font)
        load_layout.addWidget(load_label)
        self.load_from_window_pushbutton = QtWidgets.QToolButton()
        self.load_from_window_pushbutton.setText('load from window')
        self.load_from_window_pushbutton.setToolTip('copy all settings of this action from its window, as they are now')
        self.load_from_window_pushbutton.clicked.connect(self.load_from_window)
        load_layout.addWidget(self.load_from_window_pushbutton)
        self.settings_layout.addWidget(load_widget)
        for setting in self.planner.experiment_settings[self.action_comboBox.currentText()]:
            editor = setting.create_editor()
            setting_widget = QtWidgets.QWidget()
            setting_layout = QtWidgets.QVBoxLayout(setting_widget)
            setting_layout.setContentsMargins(0, 0, 0, 0)
            setting_layout.setSpacing(1)
            label = QtWidgets.QLabel(setting.label)
            label.setFont(label_font)
            setting_layout.addWidget(label)
            setting_layout.addWidget(editor)
            self.settings_layout.addWidget(setting_widget)
            self.editors[setting.name] = (setting, editor)

    def load_from_window(self):
        """ copy the current settings of the window of the action into this row """
        values = {name: setting.get_value() for name, (setting, editor) in self.editors.items()}
        problems = self.set_values(values)
        self.planner.log('loaded settings of {} from its window'.format(self.action_comboBox.currentText()))
        self.planner.log_problems(problems)

    def set_values(self, values):
        """
        values : dict
            {setting name: value}. The other settings stay as they are

        Returns
        problems : list of str
            settings that are not possible, for example because the experiment no longer has them
        """
        problems = []
        for name, value in values.items():
            if name not in self.editors:
                problems.append('{}, {}: there is no such setting'.format(self.action_comboBox.currentText(), name))
                continue
            setting, editor = self.editors[name]
            try:
                setting.write_editor(editor, value)
            except (TypeError, ValueError) as error:
                problems.append('{}, {}: {}'.format(self.action_comboBox.currentText(), setting.label, error))
        return problems

    def get_action(self):
        """
        Returns
        action : dict
            {'action': name of the action, 'settings': {setting name: value} }
        """
        settings = {name: setting.read_editor(editor) for name, (setting, editor) in self.editors.items()}
        return {'action': self.action_comboBox.currentText(), 'settings': settings}

    def setting_problems(self):
        """
        Returns
        problems : list of str
            what is wrong with the settings of this row, as '<setting label>: <problem>'
        """
        problems = []
        for setting, editor in self.editors.values():
            problem = setting.problem(setting.read_editor(editor))
            if problem is not None:
                problems.append('{}: {}'.format(setting.label, problem))
        return problems

    def set_action(self, action):
        """
        action : dict
            as returned by get_action(). Settings not included in the dict are left at default values.

        Returns
        problems : list of str
            see set_values()
        """
        self.action_comboBox.setCurrentText(action['action'])
        self.setup_settings()
        return self.set_values(action.get('settings', {}))

    def set_active(self, active):
        """ highlight the row while its measurement is running """
        self.setProperty('active', active)
        for widget in [self] + self.findChildren(QtWidgets.QFrame):
            widget.style().unpolish(widget)
            widget.style().polish(widget)


class action_group(QtWidgets.QFrame):
    """
    Group of actions that are run one after the other, and repeated a number of times.
    """

    def __init__(self, planner):
        super().__init__()
        self.planner = planner
        self.setObjectName('action_group')
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        # group cell, with group number and buttons to move, copy and remove the group.
        # Its width is set by experiment_planner.update_group_column_width() from its content
        self.group_cell = QtWidgets.QFrame()
        self.group_cell.setObjectName('table_cell')
        group_cell_layout = QtWidgets.QVBoxLayout(self.group_cell)
        group_cell_layout.setContentsMargins(6, 6, 6, 6)
        self.number_label = QtWidgets.QLabel()
        number_font = QFont(self.font())
        number_font.setPointSizeF(number_font.pointSizeF() * 1.3)
        self.number_label.setFont(number_font)
        group_cell_layout.addWidget(self.number_label)
        buttons_layout = QtWidgets.QHBoxLayout()
        buttons_layout.setSpacing(2)
        for text, tooltip, function in [('▲', 'move group up', lambda: self.planner.move_group(self, -1)),
                                        ('▼', 'move group down', lambda: self.planner.move_group(self, 1)),
                                        ('copy', 'add a copy of this group below', lambda: self.planner.copy_group(self)),
                                        ('✕', 'remove group', lambda: self.planner.remove_group(self))]:
            button = QtWidgets.QToolButton()
            button.setText(text)
            button.setToolTip(tooltip)
            button.clicked.connect(function)
            buttons_layout.addWidget(button)
        buttons_layout.addStretch()
        group_cell_layout.addLayout(buttons_layout)
        group_cell_layout.addStretch()
        layout.addWidget(self.group_cell)
        # actions of the group, followed by the button to add an action
        actions_widget = QtWidgets.QWidget()
        actions_layout = QtWidgets.QVBoxLayout(actions_widget)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(2)
        self.rows_layout = QtWidgets.QVBoxLayout()
        self.rows_layout.setSpacing(2)
        actions_layout.addLayout(self.rows_layout)
        add_action_cell = QtWidgets.QFrame()
        add_action_cell.setObjectName('table_cell')
        add_action_layout = QtWidgets.QHBoxLayout(add_action_cell)
        add_action_layout.setContentsMargins(6, 3, 6, 3)
        self.add_action_pushbutton = QtWidgets.QPushButton('+ add action')
        self.add_action_pushbutton.clicked.connect(lambda: self.add_action())
        add_action_layout.addWidget(self.add_action_pushbutton)
        add_action_layout.addStretch()
        actions_layout.addWidget(add_action_cell)
        layout.addWidget(actions_widget, stretch=1)
        # repeat cell. Its width is set by experiment_planner.update_repeat_column_width() from its content
        self.repeat_cell = QtWidgets.QFrame()
        self.repeat_cell.setObjectName('table_cell')
        repeat_cell_layout = QtWidgets.QVBoxLayout(self.repeat_cell)
        repeat_cell_layout.setContentsMargins(6, 6, 6, 6)
        self.repeat_spinBox = QtWidgets.QSpinBox()
        self.repeat_spinBox.setRange(1, 99999)
        ignore_mouse_wheel(self.repeat_spinBox)
        repeat_cell_layout.addWidget(self.repeat_spinBox)
        self.repeat_progress_label = QtWidgets.QLabel()
        repeat_cell_layout.addWidget(self.repeat_progress_label)
        repeat_cell_layout.addStretch()
        layout.addWidget(self.repeat_cell)

    def rows(self):
        return [self.rows_layout.itemAt(i).widget() for i in range(self.rows_layout.count())]

    def add_action(self, action=None, index=None):
        """
        action : dict, optional
            as returned by action_row.get_action(). If None add an action with default settings.
        index : int, optional
            position of the new action within the group. If None add at the end.
        """
        row = action_row(self.planner, action)
        self.rows_layout.insertWidget(self.rows_layout.count() if index is None else index, row)
        return row

    def get_group(self):
        """
        Returns
        group : dict
            {'repeat': number of times the group is run, 'actions': list of actions}
        """
        return {'repeat': self.repeat_spinBox.value(), 'actions': [row.get_action() for row in self.rows()]}


class empty_sample_description_dialog(QtWidgets.QDialog):
    """
    Shown when a plan is started with an empty sample description. "continue" is enabled only after
    checking "continue without sample description", and accepts the dialog. "cancel", or closing the
    window, rejects it.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('experiment planner')
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel('The sample description text field is empty.'))
        self.continue_checkBox = QtWidgets.QCheckBox('continue without sample description')
        layout.addWidget(self.continue_checkBox)
        buttons_layout = QtWidgets.QHBoxLayout()
        buttons_layout.addStretch()
        self.continue_pushbutton = QtWidgets.QPushButton('continue')
        self.continue_pushbutton.setEnabled(False)
        self.cancel_pushbutton = QtWidgets.QPushButton('cancel')
        # Enter key cancels, so that a plan is never started by accident
        self.cancel_pushbutton.setDefault(True)
        buttons_layout.addWidget(self.continue_pushbutton)
        buttons_layout.addWidget(self.cancel_pushbutton)
        layout.addLayout(buttons_layout)
        self.continue_checkBox.toggled.connect(self.continue_pushbutton.setEnabled)
        self.continue_pushbutton.clicked.connect(self.accept)
        self.cancel_pushbutton.clicked.connect(self.reject)


class experiment_planner(QtWidgets.QWidget):
    """
    User interface to plan a sequence of measurements and run them automatically one after the other.

    datafile : hdf5_datafile
        data file where the data of all measurements of a plan is saved
    experiments : dict
        {name: window}. name is shown in the action drop-down menu, window is the object that does the
        measurement, for example transistor_transfer(smu, datafile=datafile), or a settings window, for
        example keithley_2600_ui(smu).
    """

    action_column_width = 170
    repeat_cell_margins = 12  # left + right margins of the repeat cell, added to the width of its content

    def __init__(self, datafile, experiments):
        super().__init__()
        self.datafile = datafile
        self.experiments = experiments
        self.experiment_settings = {name: get_experiment_settings(window) for name, window in experiments.items()}
        self.plan_is_running = False
        self.stop_requested = False
        self.close_when_plan_ends = False
        self.active_row = None
        self.active_experiment = None
        for window in experiments.values():
            if is_measurement_action(window):
                window.state_changed.connect(self.follow_measurement)
        self.setup_ui()
        self.add_group()

    def setup_ui(self):
        self.setWindowTitle('experiment planner')
        self.resize(1500, 800)
        # The menus and buttons follow the light or dark mode of Windows, so the table has to follow it too: a transparent
        # grey is a bit darker than a light window and a bit lighter than a dark one. The running action has the accent
        # color of Windows. The labels stay readable while a plan is running, when the table is disabled.
        text_color, accent_color = [self.palette().color(QPalette.ColorGroup.Active, role)
                                    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Highlight)]
        self.setStyleSheet("""
            QFrame#table_cell {{ background-color: rgba(128, 128, 128, 12%); }}
            QFrame#table_header {{ background-color: rgba(128, 128, 128, 30%); }}
            QFrame#action_row[active="true"] QFrame#table_cell {{ background-color: rgba({}, {}, {}, 35%); }}
            QFrame#table_cell QLabel {{ color: {}; }}
            """.format(accent_color.red(), accent_color.green(), accent_color.blue(), text_color.name()))
        layout = QtWidgets.QVBoxLayout(self)
        # description of the sample, saved as attribute of the plan group in the datafile
        sample_layout = QtWidgets.QHBoxLayout()
        sample_layout.addWidget(QtWidgets.QLabel('sample description'))
        self.sample_description_lineEdit = QtWidgets.QLineEdit()
        sample_layout.addWidget(self.sample_description_lineEdit)
        layout.addLayout(sample_layout)
        # buttons to run the plan
        controls_layout = QtWidgets.QHBoxLayout()
        self.start_pushbutton = QtWidgets.QPushButton('start plan')
        self.skip_pushbutton = QtWidgets.QPushButton('skip action')
        self.skip_pushbutton.setToolTip('stop the measurement that is running now and continue with the next action')
        self.stop_pushbutton = QtWidgets.QPushButton('stop plan')
        self.stop_pushbutton.setToolTip('stop the measurement that is running now and do not run the rest of the plan')
        self.save_plan_pushbutton = QtWidgets.QPushButton('save plan')
        self.load_plan_pushbutton = QtWidgets.QPushButton('load plan')
        self.autosave_plan_checkBox = QtWidgets.QCheckBox('autosave plan')
        self.autosave_plan_checkBox.setChecked(True)
        self.autosave_plan_checkBox.setToolTip('when a plan is started, save it in the folder of the datafile,\n'
                                               'as <datafile name>_<number>_plan.json. Existing files are not overwritten')
        self.start_pushbutton.clicked.connect(self.start_plan)
        self.skip_pushbutton.clicked.connect(self.skip_action)
        self.stop_pushbutton.clicked.connect(self.stop_plan)
        self.save_plan_pushbutton.clicked.connect(self.save_plan)
        self.load_plan_pushbutton.clicked.connect(self.load_plan)
        for button in [self.start_pushbutton, self.skip_pushbutton, self.stop_pushbutton]:
            controls_layout.addWidget(button)
        self.progressBar = QtWidgets.QProgressBar()
        self.progressBar.setFormat('%v / %m actions')
        self.progressBar.setRange(0, 1)
        self.progressBar.setValue(0)
        controls_layout.addWidget(self.progressBar, stretch=1)
        # when the plan started and will end, updated at the start of each action
        self.time_label = QtWidgets.QLabel()
        controls_layout.addWidget(self.time_label)
        controls_layout.addWidget(self.save_plan_pushbutton)
        controls_layout.addWidget(self.autosave_plan_checkBox)
        controls_layout.addWidget(self.load_plan_pushbutton)
        layout.addLayout(controls_layout)
        self.status_label = QtWidgets.QLabel('plan not running')
        layout.addWidget(self.status_label)
        # table header
        header_layout = QtWidgets.QHBoxLayout()
        header_layout.setSpacing(2)
        for text, width in [('group', 'content'), ('action', self.action_column_width),
                            ('action settings', None), ('repeat group # times', 'content')]:
            header_cell = QtWidgets.QFrame()
            header_cell.setObjectName('table_header')
            header_cell_layout = QtWidgets.QHBoxLayout(header_cell)
            header_cell_layout.setContentsMargins(6, 6, 6, 6)
            header_label = QtWidgets.QLabel(text)
            header_cell_layout.addWidget(header_label)
            if width is None:
                header_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                header_layout.addWidget(header_cell, stretch=1)
            elif width == 'content':
                # as narrow as the content of the column, see update_group_column_width() and update_repeat_column_width()
                if text == 'group':
                    self.group_header_cell = header_cell
                else:
                    # repeat column: the header text wraps onto several lines
                    header_label.setWordWrap(True)
                    self.repeat_header_cell, self.repeat_header_label = header_cell, header_label
                header_layout.addWidget(header_cell)
            else:
                header_cell.setFixedWidth(width)
                header_layout.addWidget(header_cell)
        # table of groups, in a scroll area so the plan can be arbitrarily long
        self.table_widget = QtWidgets.QWidget()
        table_layout = QtWidgets.QVBoxLayout(self.table_widget)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(2)
        self.groups_layout = QtWidgets.QVBoxLayout()
        self.groups_layout.setSpacing(2)
        table_layout.addLayout(self.groups_layout)
        add_group_cell = QtWidgets.QFrame()
        add_group_cell.setObjectName('table_header')
        add_group_layout = QtWidgets.QHBoxLayout(add_group_cell)
        add_group_layout.setContentsMargins(6, 6, 6, 6)
        self.add_group_pushbutton = QtWidgets.QPushButton('+ add group')
        self.add_group_pushbutton.clicked.connect(lambda: self.add_group())
        add_group_layout.addWidget(self.add_group_pushbutton)
        add_group_layout.addStretch()
        table_layout.addWidget(add_group_cell)
        table_layout.addStretch(1)
        self.scrollArea = QtWidgets.QScrollArea()
        self.scrollArea.setWidgetResizable(True)
        self.scrollArea.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scrollArea.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.scrollArea.setWidget(self.table_widget)
        # keep header aligned with the table columns, which are narrower by the width of the scroll bar
        header_layout.addSpacing(self.scrollArea.verticalScrollBar().sizeHint().width())
        layout.addLayout(header_layout)
        layout.addWidget(self.scrollArea, stretch=1)
        # log of what the planner has done
        self.log_plainTextEdit = QtWidgets.QPlainTextEdit()
        self.log_plainTextEdit.setReadOnly(True)
        self.log_plainTextEdit.setMaximumBlockCount(5000)
        self.log_plainTextEdit.setFixedHeight(120)
        layout.addWidget(self.log_plainTextEdit)
        self.set_plan_controls()

    # ---- editing the plan

    def groups(self):
        return [self.groups_layout.itemAt(i).widget() for i in range(self.groups_layout.count())]

    def add_group(self, group=None, index=None):
        """
        group : dict, optional
            as returned by action_group.get_group(). If None add a group with one action with default settings.
        index : int, optional
            position of the new group in the plan. If None add at the end.

        Returns
        problems : list of str
            actions and settings of group that could not be applied
        """
        problems = []
        new_group = action_group(self)
        if group is None:
            new_group.add_action()
        else:
            try:
                new_group.repeat_spinBox.setValue(group.get('repeat', 1))
            except TypeError:
                problems.append('invalid number of repeats {}'.format(group.get('repeat')))
            for action in group.get('actions', []):
                if action.get('action') not in self.experiments:
                    problems.append('unknown action {}'.format(action.get('action')))
                else:
                    row = new_group.add_action(action)
                    problems.extend(row.problems)
        self.groups_layout.insertWidget(self.groups_layout.count() if index is None else index, new_group)
        self.update_group_numbers()
        self.update_group_column_width()
        self.update_repeat_column_width()
        return problems

    def copy_group(self, group):
        """ add a copy of group, with the same actions, settings and number of repeats, right below it """
        self.add_group(group.get_group(), index=self.groups_layout.indexOf(group) + 1)

    def remove_group(self, group):
        self.groups_layout.removeWidget(group)
        group.setParent(None)
        group.deleteLater()
        self.update_group_numbers()

    def move_group(self, group, step):
        """ step : int, -1 to move the group up, +1 to move it down """
        index = self.groups_layout.indexOf(group)
        new_index = index + step
        if 0 <= new_index < self.groups_layout.count():
            self.groups_layout.removeWidget(group)
            self.groups_layout.insertWidget(new_index, group)
            self.update_group_numbers()

    def update_group_column_width(self):
        """
        Make the group column as wide as its content needs, i.e. the buttons of the group cells. The header
        and every group cell get the same width so that the column stays aligned.
        """
        widths = [self.group_header_cell.sizeHint().width()]
        widths += [group.group_cell.sizeHint().width() for group in self.groups()]
        width = max(widths)
        self.group_header_cell.setFixedWidth(width)
        for group in self.groups():
            group.group_cell.setFixedWidth(width)

    def update_repeat_column_width(self):
        """
        Make the repeat column as wide as its content needs: the repeat spin boxes, the progress labels,
        and the longest word of the header, which wraps onto several lines. All cells of the column, in
        the header and in every group, get the same width so that the column stays aligned.
        """
        font_metrics = self.repeat_header_label.fontMetrics()
        widths = [font_metrics.horizontalAdvance(word) for word in self.repeat_header_label.text().split()]
        for group in self.groups():
            widths.append(group.repeat_spinBox.sizeHint().width())
            widths.append(group.repeat_progress_label.sizeHint().width())
        width = max(widths) + self.repeat_cell_margins
        self.repeat_header_cell.setFixedWidth(width)
        for group in self.groups():
            group.repeat_cell.setFixedWidth(width)

    def update_group_numbers(self):
        for i, group in enumerate(self.groups()):
            group.number_label.setText(str(i + 1))

    def group_of_action(self, row):
        for group in self.groups():
            if row in group.rows():
                return group

    def remove_action(self, row):
        group = self.group_of_action(row)
        group.rows_layout.removeWidget(row)
        row.setParent(None)
        row.deleteLater()

    def copy_action(self, row):
        group = self.group_of_action(row)
        group.add_action(row.get_action(), index=group.rows_layout.indexOf(row) + 1)

    def move_action(self, row, step):
        """
        Move an action up or down. At the top or bottom of its group the action moves to the neighbouring group.

        step : int, -1 to move the action up, +1 to move it down
        """
        groups = self.groups()
        group = self.group_of_action(row)
        index = group.rows_layout.indexOf(row)
        new_index = index + step
        if 0 <= new_index < group.rows_layout.count():
            group.rows_layout.removeWidget(row)
            group.rows_layout.insertWidget(new_index, row)
        else:
            new_group_index = groups.index(group) + step
            if 0 <= new_group_index < len(groups):
                new_group = groups[new_group_index]
                group.rows_layout.removeWidget(row)
                new_group.rows_layout.insertWidget(new_group.rows_layout.count() if step < 0 else 0, row)

    def get_plan(self):
        """
        Returns
        plan : dict
            {'groups': [ {'repeat': N, 'actions': [ {'action': name, 'settings': {name: value} }, ...] }, ...] }
        """
        return {'groups': [group.get_group() for group in self.groups()]}

    def set_plan(self, plan):
        """
        Replace the plan in the table.

        plan : dict
            as returned by get_plan()

        Returns
        problems : list of str
            actions and settings of plan that could not be applied
        """
        for group in self.groups():
            self.remove_group(group)
        problems = []
        for group in plan.get('groups', []):
            problems.extend(self.add_group(group))
        return problems

    def save_plan(self):
        """ save the plan to a text file in json format """
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'save plan', 'experiment_plan.json', 'plan (*.json)')
        if filename != '':
            with open(filename, 'w', encoding='utf-8') as plan_file:
                json.dump(self.get_plan(), plan_file, indent=2, ensure_ascii=False)
            self.log('plan saved to {}'.format(filename))

    def autosave_plan(self):
        """
        Save the plan that is starting in the folder of the datafile, named after the datafile and the number of
        the hdf5 group of the plan, e.g. 2026-11-16_003_plan.json for group '003_plan_sample A3' of 2026-11-16.hdf5.
        An existing file is never overwritten: a number is added to the name instead, e.g. 2026-11-16_003_plan_1.json

        Returns
        filename : str
            path of the saved file
        """
        directory, datafile_name = os.path.split(os.path.abspath(self.datafile.filename))
        # without the sample description, which can have characters that Windows doesn't allow in file names
        plan_number = self.plan_group.name.strip('/').split('_')[0]
        basename = '{}_{}_plan'.format(os.path.splitext(datafile_name)[0], plan_number)
        counter = 0
        while True:
            name = basename if counter == 0 else '{}_{}'.format(basename, counter)
            filename = os.path.join(directory, name + '.json')
            try:
                # mode 'x' creates the file, and fails if it exists, so that no file is overwritten
                with open(filename, 'x', encoding='utf-8') as plan_file:
                    json.dump(self.get_plan(), plan_file, indent=2, ensure_ascii=False)
                return filename
            except FileExistsError:
                counter += 1

    def load_plan(self):
        """ replace the plan in the table with one saved with save_plan() """
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'load plan', '', 'plan (*.json)')
        if filename != '':
            try:
                with open(filename, 'r', encoding='utf-8') as plan_file:
                    plan = json.load(plan_file)
                if not isinstance(plan, dict) or not isinstance(plan.get('groups'), list):
                    raise ValueError('file does not contain a plan')
            except (OSError, ValueError) as exception:
                self.log('could not load plan from {}: {}'.format(filename, exception))
                return
            problems = self.set_plan(plan)
            self.log('plan loaded from {}'.format(filename))
            self.log_problems(problems)

    # ---- running the plan

    def start_plan(self):
        if self.plan_is_running:
            return
        for name, window in self.experiments.items():
            if is_measurement_action(window) and not window.measurement_has_ended:
                self.log('cannot start plan: a {} measurement is already running'.format(name))
                return
        # list all actions to run, in order
        self.steps = []
        for group_index, group in enumerate(self.groups()):
            N_repeats = group.repeat_spinBox.value()
            for repeat_index in range(N_repeats):
                for action_index, row in enumerate(group.rows()):
                    self.steps.append({'group': group, 'group_index': group_index,
                                       'repeat_index': repeat_index, 'N_repeats': N_repeats,
                                       'row': row, 'action_index': action_index,
                                       'action_name': row.action_comboBox.currentText()})
        if len(self.steps) == 0:
            self.log('cannot start plan: no actions in the plan')
            return
        problems = self.check_plan()
        if len(problems) > 0:
            self.log('cannot start plan: some settings are not possible')
            self.log_problems(problems)
            return
        if not self.datafile:
            self.log('cannot start plan: the datafile is closed')
            return
        sample_description = self.sample_description_lineEdit.text()
        if sample_description.strip() == '':
            # nothing has been written to the datafile yet: if cancelled, the plan simply does not start
            dialog = empty_sample_description_dialog(self)
            if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
        # each run of a plan is saved in its own group of the datafile, together with the plan itself
        self.plan_group = self.datafile.create_numbered_group(self.datafile, 'plan', sample_description)
        self.plan_group.attrs.create('plan', json.dumps(self.get_plan(), ensure_ascii=False))
        self.plan_group.attrs.create('status', 'running')
        self.datafile.save()
        if self.autosave_plan_checkBox.isChecked():
            try:
                self.log('plan saved to {}'.format(self.autosave_plan()))
            except OSError as exception:
                # the plan is also saved in the datafile, as attribute 'plan' of its group: run it anyway
                self.log('could not autosave the plan: {}. It is saved in the datafile, attribute plan of {}'.format(
                    exception, self.plan_group.name))
        self.plan_is_running = True
        self.stop_requested = False
        self.close_when_plan_ends = False
        self.step_index = -1
        self.progressBar.setRange(0, len(self.steps))
        self.progressBar.setValue(0)
        self.plan_start_time = time.time()
        for group in self.groups():
            group.repeat_progress_label.setText('')
        self.update_repeat_column_width()
        self.set_plan_controls()
        self.log('plan started, {} actions, saving in {}'.format(len(self.steps), self.plan_group.name))
        self.start_next_action()

    def check_plan(self):
        """
        Puts the settings of each action in its window without measuring, so that a plan doesn't stop after some hours
        because of a wrong setting. Also stores the expected duration of each step.

        Both can depend on the settings of the smu, for example its ranges and nplc. So the settings actions of the smu
        are carried out in their order too, and at the end the smu gets back the settings that it had, see try_first in
        settings_hints. Those of other instruments are only sent when their turn comes in the plan.

        Returns
        problems : list of str
            why the plan can't start
        """
        problems = []
        original_settings = {
            name: {setting.name: setting.get_value() for setting in self.experiment_settings[name]}
            for name, window in self.experiments.items()
            if settings_hints.get(type(window).__name__, {}).get('try_first', False)}
        for step_index, step in enumerate(self.steps):
            if step['repeat_index'] > 1:
                # as in the repeat before: only the first one can start with other settings of the smu than the next
                step['duration'] = self.steps[step_index - len(step['group'].rows())]['duration']
                continue
            name, window = step['action_name'], self.experiments[step['action_name']]
            step['duration'] = 0    # settings actions
            step_problems = step['row'].setting_problems()
            try:
                if is_measurement_action(window) or name in original_settings:
                    self.apply_settings(name, step['row'].get_action()['settings'])
                if is_measurement_action(window):
                    step_problems += window.setting_problems()
                    step['duration'] = window.expected_duration()
            except Exception as error:
                step_problems.append(str(error))
            position = 'group {}, action {}, {}'.format(step['group_index'] + 1, step['action_index'] + 1, name)
            problems += ['{}: {}'.format(position, problem) for problem in step_problems]
        for name, settings in original_settings.items():
            try:
                self.apply_settings(name, settings)
            except Exception as error:
                problems.append('{}, setting it back as it was: {}'.format(name, error))
        return list(dict.fromkeys(problems))    # without repeating those of the second repeat

    def apply_settings(self, action_name, settings):
        """
        Puts settings of an action in its window. The window of an instrument sends them to it, as when a user changes
        its widgets. Raises an error at the first one that is not possible.

        action_name : str
        settings : dict
            {setting name: value}
        """
        window = self.experiments[action_name]
        window.show_message('')
        for setting in self.experiment_settings[action_name]:
            if setting.name not in settings:
                continue
            problem = ''
            try:
                setting.set_value(settings[setting.name])
            except Exception as error:
                problem = str(error)
            problem = window.message_label.text() or problem    # the reason that the instrument gave, if there is one
            if problem:
                raise RuntimeError('{}: {}'.format(setting.label, problem))

    def start_next_action(self):
        self.step_index += 1
        if self.step_index >= len(self.steps):
            self.finish_plan('completed', 'plan completed')
            return
        step = self.steps[self.step_index]
        action = step['row'].get_action()
        action_name = action['action']
        experiment = self.experiments[action_name]
        # show what is running
        self.active_row = step['row']
        self.active_row.set_active(True)
        self.scrollArea.ensureWidgetVisible(self.active_row, 0, 40)
        step['group'].repeat_progress_label.setText('{} of {}'.format(step['repeat_index'] + 1, step['N_repeats']))
        self.update_repeat_column_width()
        description = 'group {}, repeat {} of {}, action {}: {}'.format(step['group_index'] + 1, step['repeat_index'] + 1,
                                                                       step['N_repeats'], step['action_index'] + 1, action_name)
        self.status_label.setText('running {}'.format(description))
        self.log('started {}'.format(description))
        self.show_end_time()
        self.active_experiment = experiment
        try:
            action_data_group = self.create_action_data_group(step, action)
            self.apply_settings(action_name, action['settings'])
            if is_measurement_action(experiment):
                experiment.start_measurement(action_data_group)     # follow_measurement() continues when it has ended
            else:
                QTimer.singleShot(0, self.end_action)       # after the windows have shown the change
        except Exception as error:
            self.end_action([error])

    def follow_measurement(self):
        """ moves on when the measurement of the plan has ended. Called when a measurement starts, ends or warns """
        # what counts is the state now: when this runs, the next measurement may already have started
        if not self.plan_is_running:
            return
        self.set_plan_controls()    # the window enables its start button when its measurement ends
        if is_measurement_action(self.active_experiment) and self.active_experiment.measurement_has_ended:
            for warning in self.active_experiment.warnings:
                self.log('    {}'.format(warning))
            self.end_action(self.active_experiment.measurement_errors)

    def end_action(self, errors=()):
        """
        Moves on to the next action, or ends the plan if it was stopped or if there was an error.

        errors : list of Exception, optional
            why the action failed
        """
        self.active_row.set_active(False)
        position = 'at action {} of {}'.format(self.step_index + 1, len(self.steps))
        if errors:
            # do not continue, as the state of the instruments is not known
            for error in errors:
                self.log('ERROR: {}'.format(''.join(traceback.format_exception_only(error)).strip()))
            self.finish_plan('error', 'plan stopped by an error {}. Check that instrument outputs are off.'.format(
                position))
            return
        self.progressBar.setValue(self.step_index + 1)
        if self.stop_requested:
            self.finish_plan('stopped', 'plan stopped {}'.format(position))
        else:
            self.start_next_action()

    def create_action_data_group(self, step, action):
        """
        Create the hdf5 group of an action, where a measurement saves its data, with the settings of the
        action as attributes.

        step : dict
            step of the plan, see start_plan()
        action : dict
            as returned by action_row.get_action()

        Returns
        action_data_group : h5py group
        """
        if step['action_index'] == 0:
            self.repeat_group = self.datafile.create_numbered_group(
                self.plan_group, 'group', '{}_repeat_{}'.format(step['group_index'] + 1, step['repeat_index'] + 1),
                total=sum(step['action_index'] == 0 for step in self.steps))
        settings = dict(action['settings'])
        action_data_group = self.datafile.create_numbered_group(
            self.repeat_group,
            getattr(self.experiments[action['action']], 'measurement_type', action['action'].replace(' ', '_')),
            settings.pop('description', ''), total=len(step['group'].rows()))
        for name, value in settings.items():
            action_data_group.attrs.create(name, value)
        self.datafile.save()
        return action_data_group

    def show_end_time(self):
        """ called at the start of each action, as those before can have taken a bit more or less than expected """
        remaining_time = sum(step['duration'] for step in self.steps[self.step_index:])
        if math.isfinite(remaining_time):
            end = 'ends about {}'.format(format_clock_time(time.time() + remaining_time))
        else:
            end = 'no end time, an action runs until it is skipped'
        self.time_label.setText('started {}  |  {}'.format(format_clock_time(self.plan_start_time), end))

    def finish_plan(self, status, message):
        """
        status : str
            how the plan ended, saved in its group: 'completed', 'stopped' or 'error'
        message : str
            shown to the user
        """
        self.plan_is_running = False
        self.time_label.setText('started {}  |  ended {}'.format(
            format_clock_time(self.plan_start_time), format_clock_time(time.time())))
        self.active_row = None
        self.active_experiment = None
        self.send_settings_at_the_end()
        self.plan_group.attrs.modify('status', status)
        self.datafile.save()
        self.status_label.setText(message)
        self.log(message)
        self.set_plan_controls()
        if self.close_when_plan_ends:
            self.close()

    def send_settings_at_the_end(self):
        """ of the windows that the plan has used, see at_the_end in settings_hints """
        for action_name in {step['action_name'] for step in self.steps[:self.step_index + 1]}:
            settings = settings_hints.get(type(self.experiments[action_name]).__name__, {}).get('at_the_end')
            if settings is not None:
                try:
                    self.apply_settings(action_name, settings)
                except Exception as error:
                    self.log('ERROR: {} at the end of the plan: {}'.format(action_name, error))

    def skip_action(self):
        """ stop the measurement that is running, the plan continues with the next action """
        if self.plan_is_running and is_measurement_action(self.active_experiment):
            self.log('skipping action')
            self.status_label.setText('skipping action, waiting for the measurement to stop')
            self.active_experiment.stop_measurement()

    def stop_plan(self):
        """ stop the measurement that is running and do not run the remaining actions """
        if self.plan_is_running and self.active_experiment is not None:
            self.stop_requested = True
            self.status_label.setText('stopping plan, waiting for the measurement to stop')
            if is_measurement_action(self.active_experiment):
                self.active_experiment.stop_measurement()

    def set_plan_controls(self):
        """
        The plan cannot be edited, measurements cannot be started from their own windows, and the windows of
        settings actions are greyed out, so that no instrument is changed by hand, while a plan is running.
        """
        can_edit = not self.plan_is_running
        self.start_pushbutton.setEnabled(can_edit)
        self.skip_pushbutton.setEnabled(self.plan_is_running)
        self.stop_pushbutton.setEnabled(self.plan_is_running)
        self.load_plan_pushbutton.setEnabled(can_edit)
        self.table_widget.setEnabled(can_edit)
        self.sample_description_lineEdit.setEnabled(can_edit)
        for window in self.experiments.values():
            if is_measurement_action(window):
                window.start_pushbutton.setEnabled(can_edit)
            else:
                # the planner still changes their settings: widgets of a disabled window can be set from the code
                window.setEnabled(can_edit)

    def log(self, message):
        self.log_plainTextEdit.appendPlainText('{}  {}'.format(time.strftime('%Y-%m-%d %H:%M:%S'), message))

    def log_problems(self, problems):
        """ problems : list of str, one line each """
        for problem in problems:
            self.log('    {}'.format(problem))

    def closeEvent(self, event):
        """ while a plan is running, the planner closes once the plan has been stopped and its data is saved """
        if self.plan_is_running:
            reply = QtWidgets.QMessageBox.question(self, 'experiment planner',
                                                   'A plan is running. Stop the plan and close the planner?')
            if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if self.plan_is_running:    # it can have ended while the question was shown
            self.close_when_plan_ends = True
            self.stop_plan()
            event.ignore()
            return
        event.accept()


if __name__ == '__main__' :

    from nanomol.instruments.keithley_2600 import keithley_2600, keithley_2600_ui
    from nanomol.instruments.arduino_multiplexer_12_12_1 import (arduino_multiplexer_12_12_1,
                                                                 arduino_multiplexer_12_12_1_ui)
    from nanomol.utils.hdf5_datafile import choose_datafile
    from nanomol.utils.hdf5_viewer import hdf5_viewer
    from nanomol.experiments.transistor_transfer import transistor_transfer
    from nanomol.experiments.transistor_output import transistor_output
    from nanomol.experiments.current_vs_time import current_vs_time
    from nanomol.experiments.wait import wait

    experiment_app = QtWidgets.QApplication([])

    datafile = choose_datafile()
    smu = keithley_2600('USB0::0x05E6::0x2612::4651966::INSTR')
    multiplexer = arduino_multiplexer_12_12_1('COM4')

    # its active pins are saved with every measurement
    recorded_instruments = {'multiplexer': arduino_multiplexer_12_12_1_ui(multiplexer)}
    # actions available in the planner: measurements, a wait, and settings of the smu and of the multiplexer
    experiments = {'transfer': transistor_transfer(smu, datafile, recorded_instruments),
                   'output': transistor_output(smu, datafile, recorded_instruments),
                   'current vs time': current_vs_time(smu, datafile, recorded_instruments),
                   'wait': wait(datafile),
                   'smu settings': keithley_2600_ui(smu),
                   'multiplexer set active pins': recorded_instruments['multiplexer'] }

    planner = experiment_planner(datafile, experiments)
    datafile_viewer = hdf5_viewer(datafile)

    datafile_viewer.show()
    for experiment in experiments.values():
        experiment.show()
    planner.show()

    experiment_app.exec()    # returns when the last window is closed
    for window in experiments.values():
        if is_measurement_action(window) and not window.measurement_has_ended:
            window.stop_measurement()
            window.measurement_thread.join()
    for item in (smu, multiplexer, datafile):
        item.close()
