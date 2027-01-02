# -*- coding: utf-8 -*-
"""
Created on Tue Sep  5 16:48:53 2023

@author: deankos

Start of every session in the lab: run this file. It searches the instruments connected to the computer, shows the
experiments that can run with them, and opens the windows of what is ticked.

To add an experiment or an instrument, add a line to experiment_lines or instrument_lines. A new instrument also has to
be in instrument_names of instrument_finder.
"""

import os
import threading
import traceback
from collections import namedtuple
from IPython import get_ipython
from PyQt6 import QtCore, QtWidgets, uic
from nanomol.experiments.current_vs_time import current_vs_time
from nanomol.experiments.experiment import experiment
from nanomol.experiments.experiment_planner import experiment_planner
from nanomol.experiments.transistor_laser_scan import transistor_laser_scan
from nanomol.experiments.transistor_output import transistor_output
from nanomol.experiments.transistor_transfer import transistor_transfer
from nanomol.experiments.wait import wait
from nanomol.instruments.arduino_multiplexer_12_12_1 import arduino_multiplexer_12_12_1, arduino_multiplexer_12_12_1_ui
from nanomol.instruments.arduino_shutter_controller import arduino_shutter_controller, arduino_shutter_controller_ui
from nanomol.instruments.instrument_finder import find_instruments, serial_drivers
from nanomol.instruments.keithley_2600 import keithley_2600, keithley_2600_ui
from nanomol.instruments.keithley_2600_LED_driver import keithley_2600_LED_driver_ui
from nanomol.instruments.newport_CONEX_MFA_CC import newport_CONEX_MFA_CC, newport_CONEX_MFA_CC_XY_ui
from nanomol.instruments.optosigma_GSC_01 import optosigma_GSC_01, optosigma_GSC_01_ui
from nanomol.instruments.tenma_72_2705 import tenma_72_2705, tenma_72_2705_ui
from nanomol.instruments.thorlabs_MCLS1 import thorlabs_MCLS1, thorlabs_MCLS1_ui
from nanomol.utils.data_viewer import data_viewer
from nanomol.utils.hdf5_datafile import choose_datafile
from nanomol.utils.hdf5_viewer import hdf5_viewer

# The lines under "individual instruments".
# driver : class of the instruments that the line can use
# menus : names of its drop-down menus, one for each instrument that its window needs
# window : class of the window, which takes the instruments chosen, in the order of the menus
# planner_action : name of the window in the experiment planner. None if the planner can't use it
# recorded_as : name with which all experiments record the instrument if it is ticked, see recorded_instruments in
#               transistor_points. None if they don't
instrument_line = namedtuple('instrument_line', 'driver menus window planner_action recorded_as', defaults=[None, None])
instrument_lines = {
    'smu': instrument_line(keithley_2600, ['smu'], keithley_2600_ui, 'smu settings'),
    'smu as LED driver': instrument_line(keithley_2600, ['LED smu'], keithley_2600_LED_driver_ui,
                                         'LED settings', recorded_as='LED'),
    'multiplexer': instrument_line(arduino_multiplexer_12_12_1, ['multiplexer'], arduino_multiplexer_12_12_1_ui,
                                   'multiplexer set active pins', recorded_as='multiplexer'),
    'shutters': instrument_line(arduino_shutter_controller, ['shutters'], arduino_shutter_controller_ui),
    'XY stages': instrument_line(newport_CONEX_MFA_CC, ['X stage', 'Y stage'], newport_CONEX_MFA_CC_XY_ui),
    'Z stage': instrument_line(optosigma_GSC_01, ['Z stage'], optosigma_GSC_01_ui),
    'laser': instrument_line(thorlabs_MCLS1, ['laser'], thorlabs_MCLS1_ui),
    'power supply': instrument_line(tenma_72_2705, ['power supply'], tenma_72_2705_ui) }

# The lines under "experiments".
# instruments : names of the instrument_lines that the experiment uses
# window : function(launcher) that creates the window. launcher.connected has the instrument of each drop-down menu
# planner_action : as in instrument_line
experiment_line = namedtuple('experiment_line', 'instruments window planner_action', defaults=[None])
experiment_lines = {
    'transistor transfer': experiment_line(
        ['smu'], lambda launcher: transistor_transfer(
            smu=launcher.connected['smu'], datafile=launcher.datafile,
            recorded_instruments=launcher.recorded_instruments()), 'transfer'),
    'transistor output': experiment_line(
        ['smu'], lambda launcher: transistor_output(
            smu=launcher.connected['smu'], datafile=launcher.datafile,
            recorded_instruments=launcher.recorded_instruments()), 'output'),
    'current vs time': experiment_line(
        ['smu'], lambda launcher: current_vs_time(
            smu=launcher.connected['smu'], datafile=launcher.datafile,
            recorded_instruments=launcher.recorded_instruments()), 'current vs time'),
    'transistor laser scan': experiment_line(
        ['smu', 'XY stages', 'laser', 'shutters'], lambda launcher: transistor_laser_scan(
            stage_X=launcher.connected['X stage'], stage_Y=launcher.connected['Y stage'],
            MCLS1=launcher.connected['laser'], shutter_controller=launcher.connected['shutters'],
            datafile=launcher.datafile, transistor_transfer=launcher.experiment_window('transistor transfer'))) }


class experiment_launcher(QtWidgets.QWidget):
    """
    Window to choose experiments and instruments. Ticking an experiment also ticks its instruments, as soon as it is
    clear which ones to use: a drop-down menu with more than one possible instrument is highlighted until one is chosen.
    """

    search_finished = QtCore.pyqtSignal(list, list)    # what find_instruments returns
    console_is_closing = QtCore.pyqtSignal()
    # soft yellow with black text, also in the opened list, where dark mode would otherwise write in white
    highlight = '''QComboBox, QComboBox QAbstractItemView, QComboBox QAbstractItemView::item {
                       background-color: #dcc681; color: black; }
                   QComboBox QAbstractItemView::item:selected { background-color: #b39645; }'''

    def __init__(self):
        super().__init__()
        uic.loadUi(os.path.join(os.path.dirname(__file__), 'experiment_launcher.ui'), self)
        self.found = {}                # {address: found_instrument}
        self.ticked_by_hand = set()    # instrument lines that stay ticked when no experiment uses them
        self.connected = {}            # {name of the drop-down menu: instrument}
        self.datafile = None
        self.windows = {}              # {name of the line: window}
        self.checkBoxes, self.uses_labels, self.menu_labels, self.menus = {}, {}, {}, {}
        self.add_experiment_lines()
        self.add_instrument_lines()
        self.search_pushButton.clicked.connect(self.search)
        self.start_pushButton.clicked.connect(self.start)
        self.search_finished.connect(self.show_instruments)
        self.search()

    def add_experiment_lines(self):
        for row, name in enumerate([*experiment_lines, 'experiment planner']):
            self.checkBoxes[name] = QtWidgets.QCheckBox(name)
            self.checkBoxes[name].clicked.connect(self.experiment_clicked)
            self.uses_labels[name] = QtWidgets.QLabel(wordWrap=True)
            self.experiments_gridLayout.addWidget(self.checkBoxes[name], row, 0)
            self.experiments_gridLayout.addWidget(self.uses_labels[name], row, 1)

    def add_instrument_lines(self):
        row = 0
        for name, line in instrument_lines.items():
            self.checkBoxes[name] = QtWidgets.QCheckBox(name)
            self.checkBoxes[name].clicked.connect(lambda ticked, name=name: self.instrument_clicked(name, ticked))
            self.instruments_gridLayout.addWidget(self.checkBoxes[name], row, 0)
            for menu_name in line.menus:
                self.menu_labels[menu_name], self.menus[menu_name] = QtWidgets.QLabel(menu_name), QtWidgets.QComboBox()
                self.menus[menu_name].activated.connect(
                    lambda index, name=name, menu_name=menu_name: self.instrument_chosen(name, menu_name))
                self.instruments_gridLayout.addWidget(self.menu_labels[menu_name], row, 1)
                self.instruments_gridLayout.addWidget(self.menus[menu_name], row, 2)
                row += 1

    # ---- search

    def search(self):
        """ searches the instruments, in a thread so that the window doesn't freeze """
        self.setEnabled(False)
        self.message_label.setText('searching instruments...')
        threading.Thread(target=self.run_search).start()

    def run_search(self):
        try:
            self.search_finished.emit(*find_instruments())
        except Exception as error:
            self.search_finished.emit([], ['the search failed: {}'.format(error)])

    def show_instruments(self, instruments, problems):
        """
        Puts the instruments found in the drop-down menus, and greys out what can't be used. For the arguments see
        find_instruments().
        """
        self.setEnabled(True)
        self.problems_label.setText('\n'.join(problems))
        self.problems_label.setVisible(len(problems) > 0)
        self.found = {instrument.address: instrument for instrument in instruments}
        for name, line in instrument_lines.items():
            is_available = self.is_available(name)
            self.checkBoxes[name].setEnabled(is_available)
            for menu_name in line.menus:
                menu = self.menus[menu_name]
                address_before = menu.currentData()
                self.menu_labels[menu_name].setEnabled(is_available)
                menu.setEnabled(is_available)
                menu.clear()
                for address in self.usable_addresses(name):
                    port = ' ({})'.format(address) if line.driver in serial_drivers else ''
                    menu.addItem(self.found[address].name + port, address)
                menu.setPlaceholderText('choose' if is_available else 'not found')
                menu.setCurrentIndex(menu.findData(address_before))    # -1, nothing chosen, if it isn't there any more
            if not is_available:
                self.ticked_by_hand.discard(name)
        for name, line in experiment_lines.items():
            is_available = all(self.is_available(used_name, for_experiment=True) for used_name in line.instruments)
            self.checkBoxes[name].setEnabled(is_available)
            self.uses_labels[name].setEnabled(is_available)
            if not is_available:
                self.checkBoxes[name].setChecked(False)
        self.experiment_clicked()

    def usable_addresses(self, name, for_experiment=False):
        """ addresses of the instruments found that a line can use. The experiments need an smu with two channels """
        channels_needed = 2 if for_experiment and name == 'smu' else 0
        return [address for address, instrument in self.found.items()
                if instrument.driver is instrument_lines[name].driver
                and (channels_needed == 0 or len(instrument.identified.channels) >= channels_needed)]

    def is_available(self, name, for_experiment=False):
        return len(self.usable_addresses(name, for_experiment)) >= len(instrument_lines[name].menus)

    # ---- what is ticked and chosen

    def ticked_lines(self):
        """ {name: line} of the experiments and instruments that are ticked """
        return {name: line for name, line in [*experiment_lines.items(), *instrument_lines.items()]
                if self.checkBoxes[name].isChecked()}

    def recorded_lines(self):
        """ {name: line} of the ticked instruments that the experiments record """
        return {name: line for name, line in self.ticked_lines().items()
                if isinstance(line, instrument_line) and line.recorded_as is not None}

    def used_by_experiments(self):
        """ names of the instrument lines that the ticked experiments use """
        return {name for line in self.ticked_lines().values() if isinstance(line, experiment_line)
                for name in line.instruments}

    def is_chosen(self, name):
        """ True if each drop-down menu of an instrument line has an instrument """
        return all(self.menus[menu_name].currentIndex() >= 0 for menu_name in instrument_lines[name].menus)

    def experiment_clicked(self):
        """ ticks the instruments that the experiments use, and unticks those that they don't use any more """
        self.choose_single_options()
        used_by_experiments = self.used_by_experiments()
        for name in instrument_lines:
            self.checkBoxes[name].setChecked(name in self.ticked_by_hand or
                                             (name in used_by_experiments and self.is_chosen(name)))
        self.update_window()

    def instrument_clicked(self, name, ticked):
        if ticked:
            self.ticked_by_hand.add(name)
        else:
            self.ticked_by_hand.discard(name)
        self.choose_single_options()
        self.update_window()

    def instrument_chosen(self, name, menu_name):
        """ ticks the line of a drop-down menu in which the user has chosen an instrument """
        for other_name in instrument_lines[name].menus:
            if other_name != menu_name and self.menus[other_name].currentData() == self.menus[menu_name].currentData():
                self.menus[other_name].setCurrentIndex(-1)    # for example, choosing the X stage as Y swaps them
        self.choose_single_options()
        if self.is_chosen(name) and not self.checkBoxes[name].isChecked():
            self.checkBoxes[name].setChecked(True)
            if name not in self.used_by_experiments():
                self.ticked_by_hand.add(name)
        self.update_window()

    def choose_single_options(self):
        """ chooses the instrument in the empty drop-down menus that have only one possible instrument left """
        used_by_experiments = self.used_by_experiments()
        for name, line in instrument_lines.items():
            for menu_name in line.menus:
                chosen_in_line = [self.menus[other_name].currentData() for other_name in line.menus]
                options = [address for address in self.usable_addresses(name, name in used_by_experiments)
                           if address not in chosen_in_line]
                if self.menus[menu_name].currentIndex() < 0 and len(options) == 1:
                    self.menus[menu_name].setCurrentIndex(self.menus[menu_name].findData(options[0]))

    # ---- texts of the window

    def update_window(self):
        """ shows what the experiments use, what is still to choose, and whether everything is ready to start """
        for name in experiment_lines:
            self.uses_labels[name].setText(self.uses_text(name))
        actions = [line.planner_action for line in self.ticked_lines().values() if line.planner_action is not None]
        self.uses_labels['experiment planner'].setText(', '.join([*actions, 'wait']))
        used_by_experiments = self.used_by_experiments()
        for name, line in instrument_lines.items():
            for menu_name in line.menus:
                to_choose = self.menus[menu_name].currentIndex() < 0 and (
                    name in used_by_experiments or self.checkBoxes[name].isChecked())
                self.menus[menu_name].setStyleSheet(self.highlight if to_choose else '')
        what_to_do = self.what_to_do()
        self.message_label.setText(what_to_do)
        self.start_pushButton.setEnabled(what_to_do == '')

    def uses_text(self, experiment_name):
        """ the names of the instruments that an experiment uses, or what is still to choose or missing """
        texts = []
        for name in experiment_lines[experiment_name].instruments:
            is_available = self.is_available(name, for_experiment=True)
            for menu_name in instrument_lines[name].menus:
                address = self.menus[menu_name].currentData()
                if not is_available:
                    texts.append('{} (not found)'.format('smu with two channels' if name == 'smu' else menu_name))
                elif address is None:
                    texts.append('{} (choose below)'.format(menu_name))
                else:
                    texts.append(self.found[address].name)
        for name, line in self.recorded_lines().items():
            address = self.menus[line.menus[0]].currentData()
            instrument_name = 'choose below' if address is None else self.found[address].name
            texts.append('{} ({})'.format(line.recorded_as, instrument_name))
        return 'uses: ' + ', '.join(texts)

    def what_to_do(self):
        """ what the user still has to do before the start, as a text. '' if everything is ready """
        used_by_experiments = self.used_by_experiments()
        menu_of_address = {}
        for name, line in instrument_lines.items():
            if name not in used_by_experiments and not self.checkBoxes[name].isChecked():
                continue
            for menu_name in line.menus:
                address = self.menus[menu_name].currentData()
                if address is None:
                    return 'Choose the {}.'.format(menu_name)
                if address not in self.usable_addresses(name, name in used_by_experiments):
                    return 'The experiments need an smu with two channels.'
                if address in menu_of_address:
                    return '{} is chosen both as {} and as {}.'.format(
                        self.found[address].name, menu_of_address[address], menu_name)
                menu_of_address[address] = menu_name
            if not self.checkBoxes[name].isChecked():
                return 'Tick {}: an experiment uses it.'.format(name)
        if not self.ticked_lines():
            return 'Tick what you want to use.'
        return ''

    # ---- start and end

    def start(self):
        """ opens the windows of everything that is ticked, and closes this one. If something fails, it stays open """
        self.setEnabled(False)
        self.message_label.setText('connecting...')
        self.message_label.repaint()    # now, because connecting blocks the window
        try:
            self.connect_instruments()
            self.create_windows()
        except Exception as error:
            traceback.print_exc()
            self.close_instruments()
            self.message_label.setText(str(error))
            self.setEnabled(True)
            return
        for window in self.windows.values():
            window.show()
        self.close()

    def connect_instruments(self):
        for name, line in self.ticked_lines().items():
            if isinstance(line, instrument_line):
                for menu_name in line.menus:
                    address = self.menus[menu_name].currentData()
                    try:
                        self.connected[menu_name] = line.driver(address)
                    except Exception as error:
                        raise RuntimeError('{}: {}'.format(self.found[address].name, error)) from error

    def create_windows(self):
        """ creates the windows of everything that is ticked, and first asks for a datafile if there are experiments """
        ticked_lines = self.ticked_lines()
        planner_is_ticked = self.checkBoxes['experiment planner'].isChecked()
        if planner_is_ticked or self.used_by_experiments():
            self.datafile = choose_datafile(parent=self)
            self.windows['datafile viewer'] = hdf5_viewer(self.datafile)
            self.windows['data viewer'] = data_viewer(self.datafile, is_session=True)
        for name, line in ticked_lines.items():
            if isinstance(line, instrument_line):
                self.windows[name] = line.window(*[self.connected[menu_name] for menu_name in line.menus])
        for name, line in ticked_lines.items():
            if isinstance(line, experiment_line):    # after the instruments, because it can record their windows
                self.experiment_window(name)
        if planner_is_ticked:
            self.windows['wait'] = wait(self.datafile)
            actions = {line.planner_action: self.windows[name] for name, line in ticked_lines.items()
                       if line.planner_action is not None}
            self.windows['experiment planner'] = experiment_planner(
                self.datafile, {**actions, 'wait': self.windows['wait']})
        for window in self.windows.values():
            if isinstance(window, experiment):
                window.measurement_saved.connect(self.windows['data viewer'].show_new_measurement)

    def recorded_instruments(self):
        """ returns {name with which it is recorded: window} of the instruments that the experiments record """
        return {line.recorded_as: self.windows[name] for name, line in self.recorded_lines().items()}

    def experiment_window(self, name):
        """ returns the window of an experiment, and creates it if it isn't there yet """
        if name not in self.windows:
            self.windows[name] = experiment_lines[name].window(self)
        return self.windows[name]

    def run(self):
        """
        Shows the launcher. Returns when the last window is closed, and also when the user closes or restarts the console
        with windows open: Python is then ended 2.5 s later without closing any window, so the instruments have to be
        closed before. When Spyder itself is closed, Python is ended at once, and nothing can be done.
        """
        def leave_windows(change):      # called in a thread of the console
            self.console_is_closing.emit()

        self.show()
        self.console_is_closing.connect(QtWidgets.QApplication.exit, QtCore.Qt.ConnectionType.QueuedConnection)
        console = get_ipython()         # None if this doesn't run in an IPython console, such as those of Spyder
        if console is not None:
            console.observe(leave_windows, 'exit_now')
        try:
            QtWidgets.QApplication.exec()
        except KeyboardInterrupt:       # the console also sends this when it closes
            pass
        if console is not None:
            console.unobserve(leave_windows, 'exit_now')

    def stop_measurements(self):
        """ stops the measurements that are still running, and waits until they have turned off what they use """
        running = True
        while running:    # more than once, because a laser scan can start its next transfer meanwhile
            running = [(window, name) for window in self.windows.values()
                       for name in ('measurement', 'grid_scan', 'parameter_sweep')
                       if hasattr(window, name + '_thread') and getattr(window, name + '_thread').is_alive()]
            for window, name in running:
                getattr(window, 'stop_' + name)()
                getattr(window, name + '_thread').join(timeout=0.1)

    def close_instruments(self):
        """ closes the instruments and the datafile, each of them also if another one can't be closed """
        planner = self.windows.get('experiment planner')
        if planner is not None:
            planner.stop_plan()
        self.stop_measurements()
        QtWidgets.QApplication.processEvents()      # the planner notes that its measurement and its plan have ended
        for item in [*self.connected.values(), self.datafile]:
            try:
                if item is not None:
                    item.close()
            except Exception:
                traceback.print_exc()
        self.connected, self.datafile, self.windows = {}, None, {}


if __name__ == '__main__' :

    app = QtWidgets.QApplication([])
    launcher = experiment_launcher()
    launcher.run()
    launcher.close_instruments()
