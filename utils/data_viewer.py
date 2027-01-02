# -*- coding: utf-8 -*-
"""
Created on Fri Jan  1 21:00:00 2027

@author: deankos
"""

import os
import numpy as np
from PyQt6 import QtCore, QtGui, QtWidgets, uic
import pyqtgraph as pg
from nanomol.utils import datafile_reader
from nanomol.utils.hdf5_datafile import choose_datafile
from nanomol.utils.interactive_ui import interactive_ui


class raw_table(QtCore.QAbstractTableModel):
    """
    All datasets of some curves, for a QTableView. Each one is a column, or several if it has two dimensions. Its name
    and attributes are in the header. Qt only asks for the cells that are visible, so that long curves take no time.
    """

    def __init__(self, curves):
        """ curves : dict, see find_curves() of datafile_reader """
        super().__init__()
        self.headers = []
        self.columns = []
        for curve_name, curve in curves.items():
            for name, dataset in datafile_reader.get_datasets(curve).items():
                attributes = ['{} = {}'.format(attribute, datafile_reader.format_value(value))
                              for attribute, value in dataset.attrs.items()]
                for column_name, values in datafile_reader.read_columns(dataset).items():
                    lines = [name + column_name, *attributes]
                    self.headers.append('\n'.join([curve_name, *lines] if len(curves) > 1 else lines))
                    self.columns.append(values)
        self.number_of_rows = max([len(values) for values in self.columns], default=0)

    def rowCount(self, parent=None):
        return self.number_of_rows

    def columnCount(self, parent=None):
        return len(self.columns)

    def data(self, index, role):
        if role == QtCore.Qt.ItemDataRole.DisplayRole and index.row() < len(self.columns[index.column()]):
            return datafile_reader.format_value(self.columns[index.column()][index.row()])

    def headerData(self, section, orientation, role):
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if orientation == QtCore.Qt.Orientation.Vertical:
                return str(section + 1)
            if section < len(self.headers):     # Qt also asks for the first one of an empty table
                return self.headers[section]


class data_viewer(interactive_ui):
    """
    Window to look at the measurements of a datafile, which it never changes.

    The list shows the groups of the datafile, with the newest measurement at the top. A click on one plots its curves:
    the first y against the first x, as labelled by the experiment, see datafile_reader. The user can choose other ones.
    The window keeps this choice for all measurements that start with the same x and y, until it is closed.
    The raw tab has the same curves as numbers, with all their datasets. The tab at the right edge shows and hides the
    attributes of the selected group, and of the groups that contain it.

    During a session in the lab, the window also shows each measurement when it ends, if "show newest automatically" is
    ticked: connect the signal measurement_saved of each experiment to show_new_measurement().
    """

    largest_legend = 20         # curves. With more of them, the legend would cover the plot
    attributes_width = 340      # px

    def __init__(self, datafile, is_session=False):
        """
        datafile : hdf5_datafile
        is_session : bool, optional
            True: experiments are adding measurements to the datafile, and close it at the end
            False: the window closes the datafile
        """
        super().__init__()
        uic.loadUi(os.path.join(os.path.dirname(__file__), 'data_viewer.ui'), self)
        self.datafile = datafile
        self.is_session = is_session
        self.other_viewers = []     # opened with "open datafile". Kept here, because Python deletes unused windows
        self.curves = {}        # the ones that are shown, see find_curves() of datafile_reader
        self.choices = {}       # {(first x, first y): (x, y, x is logarithmic, y is logarithmic) chosen by the user}
        self.create_plot()
        self.create_attributes_tab()
        self.splitter.setSizes([300, 1100, 0])     # px, and the same proportions in a larger window
        self.list_treeWidget.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.list_treeWidget.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.list_treeWidget.header().setStretchLastSection(False)
        self.list_treeWidget.itemExpanded.connect(self.add_rows)
        self.list_treeWidget.currentItemChanged.connect(self.show_selected)
        self.attributes_treeWidget.setColumnWidth(0, 200)
        self.raw_tableView.horizontalHeader().setResizeContentsPrecision(0)     # fits the columns to the visible rows
        self.newest_checkBox.setVisible(is_session)
        self.newest_path = None                 # group of the last measurement that has ended since the window is open
        self.newest_checkBox.clicked.connect(self.select_newest)
        self.open_pushButton.clicked.connect(self.open_datafile)
        self.tabWidget.currentChanged.connect(self.show_raw)
        # these signals come only from the user, not when the code changes the widgets
        for comboBox in (self.x_comboBox, self.y_comboBox):
            comboBox.activated.connect(self.plot_chosen)
        for checkBox in (self.x_log_checkBox, self.y_log_checkBox):
            checkBox.clicked.connect(self.plot_chosen)
        self.reset_pushButton.clicked.connect(self.reset_plot)
        self.show_datafile()

    def create_plot(self):
        """ in the colors of the window, which are dark if Windows is in dark mode """
        text_color = self.palette().color(QtGui.QPalette.ColorRole.Text)
        background = self.palette().color(QtGui.QPalette.ColorRole.Base)
        self.curve_lightness = 0.6 if background.lightnessF() < 0.5 else 0.4    # from 0, black, to 1, white
        self.plot = pg.PlotWidget(background=background)
        for name in ('bottom', 'left'):
            self.plot.getAxis(name).setPen(text_color)
            self.plot.getAxis(name).setTextPen(text_color)
        background.setAlphaF(0.7)
        self.plot.addLegend(labelTextColor=text_color, brush=background)
        self.plot_layout.addWidget(self.plot)

    # ---- list of measurements

    def open_datafile(self):
        """ asks for another datafile, and shows it in a new window, to compare it with the present one """
        try:
            datafile = choose_datafile(mode='r', parent=self)
        except RuntimeError as error:
            self.show_message(str(error))
            return
        viewer = data_viewer(datafile)
        self.other_viewers.append(viewer)
        viewer.show()

    def closeEvent(self, event):
        """ called by Qt when the window is closed """
        if not self.is_session:
            self.datafile.close()       # other programs can then move the datafile, or write in it

    def show_datafile(self):
        """ shows the list of measurements, and the newest one """
        filename = os.path.basename(self.datafile.filename)
        self.setWindowTitle('{} - data viewer'.format(filename))
        self.datafile_row = QtWidgets.QTreeWidgetItem([filename])
        self.datafile_row.setData(0, QtCore.Qt.ItemDataRole.UserRole, self.datafile.name)
        self.list_treeWidget.addTopLevelItem(self.datafile_row)
        self.add_rows(self.datafile_row)
        self.datafile_row.setExpanded(True)
        self.list_treeWidget.setCurrentItem(self.datafile_row.child(0) or self.datafile_row)

    def get_path(self, row):
        """ returns the full name of the group that a row of the list stands for """
        return row.data(0, QtCore.Qt.ItemDataRole.UserRole)

    def add_rows(self, row):
        """ adds the rows of the groups within a group that are not in the list yet: all of them the first time """
        known_paths = [self.get_path(row.child(index)) for index in range(row.childCount())]
        for subgroup in datafile_reader.get_subgroups(self.datafile[self.get_path(row)]):
            if subgroup.name not in known_paths:
                new_row = QtWidgets.QTreeWidgetItem([datafile_reader.get_name(subgroup)])
                new_row.setToolTip(0, new_row.text(0))
                new_row.setData(0, QtCore.Qt.ItemDataRole.UserRole, subgroup.name)
                # measurements from new to old, and what is within each one in its own order
                row.insertChild(0 if row is self.datafile_row else row.childCount(), new_row)
                self.update_row(new_row)

    def update_row(self, row):
        """ shows the time of a group, and if it can be expanded: if a click on it doesn't already show all it has """
        group = self.datafile[self.get_path(row)]
        timestamp = str(group.attrs.get('timestamp', ''))
        row.setText(1, timestamp[11:16])    # hh:mm
        row.setToolTip(1, timestamp)
        is_expandable = (datafile_reader.find_single_curve(group) is None
                         and len(datafile_reader.get_subgroups(group)) > 0)
        row.setChildIndicatorPolicy(QtWidgets.QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator if is_expandable else
                                    QtWidgets.QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)

    def show_new_measurement(self, path):
        """
        Adds a measurement that has just ended to the list, and selects it if "show newest automatically" is ticked.

        path : str
            full name of its group
        """
        self.find_row(path)
        if datafile_reader.find_curves(self.datafile[path]):    # a wait has none
            self.newest_path = path
            self.select_newest()

    def find_row(self, path):
        """ returns the row of a group. Adds the rows on the way to it that are not in the list yet """
        row = self.datafile_row
        while self.get_path(row) != path:
            self.add_rows(row)
            rows = [row.child(index) for index in range(row.childCount())]
            row = next(inner_row for inner_row in rows if (path + '/').startswith(self.get_path(inner_row) + '/'))
            self.update_row(row)
        return row

    def select_newest(self):
        if self.newest_checkBox.isChecked() and self.newest_path is not None:
            self.list_treeWidget.collapseAll()      # selecting a row expands the ones that contain it
            self.list_treeWidget.setCurrentItem(self.find_row(self.newest_path))

    def show_selected(self):
        """ shows the curves and attributes of the group that is selected in the list """
        group = self.datafile[self.get_path(self.list_treeWidget.currentItem())]
        self.curves = datafile_reader.find_curves(group)
        self.show_attributes(group)
        self.show_raw()
        self.show_plot()
        if not self.curves:
            has_subgroups = len(datafile_reader.get_subgroups(group)) > 0
            self.show_message('Choose a measurement within this group.' if has_subgroups else 'This group has no data.')

    # ---- attributes and raw data

    def create_attributes_tab(self):
        """ adds the tab at the right edge, with its text from top to bottom """
        self.attributes_tabBar = QtWidgets.QTabBar(shape=QtWidgets.QTabBar.Shape.RoundedEast)
        self.attributes_tabBar.addTab('')
        self.attributes_tabBar.tabBarClicked.connect(
            lambda: self.set_attributes_visible(self.attributes_treeWidget.isHidden()))
        self.attributes_tab_layout.insertWidget(0, self.attributes_tabBar)
        self.set_attributes_visible(False)

    def set_attributes_visible(self, is_visible):
        """ the plot makes room for the attributes, and the list keeps its width """
        list_width, plot_width, attributes_width = self.splitter.sizes()
        self.attributes_treeWidget.setVisible(is_visible)
        new_width = self.attributes_width if is_visible else 0
        self.splitter.setSizes([list_width, plot_width + attributes_width - new_width, new_width])
        # the arrows turn with the text: they point to where the attributes go, right or left
        self.attributes_tabBar.setTabText(0, '▲ attributes' if is_visible else '▼ attributes')

    def show_attributes(self, group):
        """ shows the attributes of a group, and of those that belong to it, see get_levels() of datafile_reader """
        scrollbar = self.attributes_treeWidget.verticalScrollBar()
        position = scrollbar.value()
        self.attributes_treeWidget.clear()
        for level in datafile_reader.get_levels(group):
            if len(level.attrs) == 0:
                continue
            title_row = QtWidgets.QTreeWidgetItem([datafile_reader.get_name(level) or 'datafile'])
            self.attributes_treeWidget.addTopLevelItem(title_row)
            title_row.setFirstColumnSpanned(True)
            for name, value in level.attrs.items():
                attribute_row = QtWidgets.QTreeWidgetItem(title_row, [name, datafile_reader.format_value(value)])
                attribute_row.setToolTip(0, name)
                attribute_row.setToolTip(1, attribute_row.text(1))
            title_row.setExpanded(True)
        scrollbar.setValue(position)    # the same ones stay in view from one measurement to the next

    def show_raw(self):
        """ fills the table of the raw tab, only when it is visible: reading all datasets can take a while """
        if self.tabWidget.currentWidget() is self.raw_tab:
            self.raw_table = raw_table(self.curves)     # replaces the previous one, which is then deleted
            self.raw_tableView.setModel(self.raw_table)
            self.raw_tableView.resizeColumnsToContents()

    # ---- plot

    def show_plot(self):
        """ plots the curves with the x and y that the user chose for this type of measurement, or the first ones """
        x_names, y_names, self.first_plot = [], [], ('', '')
        if self.curves:
            curve = list(self.curves.values())[0]
            x_names, y_names = datafile_reader.get_plot_choices(curve)
            self.first_plot = datafile_reader.get_first_plot(curve)
        x_name, y_name, x_is_log, y_is_log = self.choices.get(self.first_plot, (*self.first_plot, False, False))
        for comboBox, names, name in ((self.x_comboBox, x_names, x_name), (self.y_comboBox, y_names, y_name)):
            comboBox.clear()
            comboBox.addItems(names)
            comboBox.setCurrentText(name)   # if this measurement doesn't have it, the first one stays
        self.x_log_checkBox.setChecked(x_is_log)
        self.y_log_checkBox.setChecked(y_is_log)
        self.draw_curves()

    def plot_chosen(self):
        """ keeps what the user has chosen, and plots it """
        self.choices[self.first_plot] = (self.x_comboBox.currentText(), self.y_comboBox.currentText(),
                                         self.x_log_checkBox.isChecked(), self.y_log_checkBox.isChecked())
        self.draw_curves()

    def reset_plot(self):
        self.choices.pop(self.first_plot, None)
        self.show_plot()

    def draw_curves(self):
        """ draws the curves with the x, y and scales that are chosen in the window """
        x_name, y_name = self.x_comboBox.currentText(), self.y_comboBox.currentText()
        x_is_log, y_is_log = self.x_log_checkBox.isChecked(), self.y_log_checkBox.isChecked()
        self.reset_pushButton.setEnabled(self.first_plot in self.choices)
        self.plot.clear()
        self.plot.setLogMode(x=x_is_log, y=y_is_log)
        self.plot.enableAutoRange()
        self.show_axis_label('bottom', x_name, x_is_log)
        self.show_axis_label('left', y_name, y_is_log)
        for number, (curve, legend) in enumerate(zip(self.curves.values(), self.get_legends())):
            points = datafile_reader.read_points(curve, x_name, y_name)
            if points is not None:
                x, y = points
                color = QtGui.QColor.fromHslF(number / len(self.curves), 0.9, self.curve_lightness)
                line = self.plot.plot(abs(x) if x_is_log else x, abs(y) if y_is_log else y, name=legend, pen=color)
                # long curves are drawn faster, and look the same. Not for voltage loops: it would leave out most points
                line.setDownsampling(auto=bool((np.diff(x) > 0).all()), method='peak')
        if self.curves and y_name == '':
            self.show_message('There is nothing to plot in this group. The raw tab shows all its data.')
        elif self.curves and len(self.plot.listDataItems()) == 0:
            self.show_message('x and y have a different number of points.')
        else:
            self.show_message('')

    def get_legends(self):
        """ returns the text of each curve in the legend: its name, and the attributes that differ between them """
        if not 1 < len(self.curves) <= self.largest_legend:
            return [None] * len(self.curves)
        differences = datafile_reader.find_differences(list(self.curves.values()))
        return [', '.join([name, difference]).removesuffix(', ')
                for name, difference in zip(self.curves, differences)]

    def show_axis_label(self, axis_name, name, is_log):
        """ axis_name : 'bottom' or 'left' """
        units = [datafile_reader.get_unit(curve, name) for curve in self.curves.values() if name in curve]
        axis = self.plot.getAxis(axis_name)
        axis.setLabel('|{}|'.format(name) if is_log else name, units=units[0] if units else '')
        axis.enableAutoSIPrefix(not is_log)     # 10⁻⁹ A instead of 0.001 µA


if __name__ == '__main__' :

    viewer_app = QtWidgets.QApplication([])
    viewer = data_viewer(choose_datafile(mode='r'))
    viewer.show()
    viewer_app.exec()
