# -*- coding: utf-8 -*-
"""
Live plots of a measurement, the same for all experiments. In the window of an experiment, with two plots:

    self.live_plot = live_plot([('V_GS [V]', 'I_GS [A]'), ('V_GS [V]', 'I_DS [A]')])
    self.plot_layout.addWidget(self.live_plot)

In the measurement, one (x, y) for each plot at every point:

    self.live_plot.clear(number_of_curves=3)
    for V_DS in (-1, -5, -10):
        self.live_plot.new_curve('V_DS={}'.format(V_DS))
        for ...:
            self.live_plot.new_point((V_GS, I_GS), (V_GS, I_DS))

These three functions only store the data: they take almost no time, and the measurement thread can call them. Qt only
allows drawing in the main thread, which draw() does as soon as it can.
"""

import time
import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore, QtWidgets


class plot_curve:
    """
    One curve in all plots of a live_plot.

    name : str
        shown in the legends, '' to leave it out
    color : QColor
    number_of_plots : int
    """

    def __init__(self, name, color, number_of_plots):
        self.name = name
        self.color = color
        self.data = np.empty((2 * number_of_plots, 1000))   # rows: x and y of the first plot, then of the second, ...
        self.number_of_points = 0
        self.lines = []             # one in each plot, added by draw()
        self.is_up_to_date = False  # True once the finished curve is drawn: it isn't drawn again at each new point

    def add_points(self, points):
        """ points : as in live_plot.new_point """
        points = np.array(points, dtype=float).reshape(len(self.data), -1)
        number_of_points = self.number_of_points + points.shape[1]
        if number_of_points > self.data.shape[1]:
            # twice the space each time it is full, so that this is rarely needed
            larger_data = np.empty((len(self.data), 2 * number_of_points))
            larger_data[:, :self.number_of_points] = self.data[:, :self.number_of_points]
            self.data = larger_data
        self.data[:, self.number_of_points:number_of_points] = points
        self.number_of_points = number_of_points    # last, so that draw() never finds a point that is only half stored


class live_plot(QtWidgets.QWidget):
    """
    One or more plots, one above the other, that follow a measurement without slowing it down:
    - A new point asks for a redraw, and nothing is redrawn without new points. If drawing takes long, the redraw waits
      until drawing_share is kept, and then shows all points that arrived meanwhile.
    - A long curve is split into number_of_groups groups, and only the lowest and highest point of each one are drawn.
      It looks the same, because there is at least one group for each pixel. Zooming in shows all points.

    axis_labels : list of (str, str)
        labels of the x and y axis of each plot
    """
    drawing_share = 0.05        # largest part of the time that is spent on drawing
    number_of_groups = 4000     # enough for a plot as wide as a 4K display, 3840 pixels
    draw_requested = QtCore.pyqtSignal()

    def __init__(self, axis_labels):
        super().__init__()
        self.number_of_curves = 1
        self.curves = []            # replaced by a new list at each measurement
        self.drawn_curves = self.curves
        self.is_draw_requested = False
        self.is_drawing = False
        self.is_log_scale = False
        self.last_draw_duration = 0
        self.next_draw_time = 0
        self.draw_timer = QtCore.QTimer(self, singleShot=True)      # started by each request, not periodic
        self.draw_timer.timeout.connect(self.draw)
        # queued: also a request from the main thread waits its turn, instead of interrupting another redraw
        self.draw_requested.connect(self.schedule_draw, QtCore.Qt.ConnectionType.QueuedConnection)

        self.plots = []
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for x_label, y_label in axis_labels:
            plot = pg.PlotWidget(background='w')
            plot.setLabel('bottom', x_label, color='black')
            plot.setLabel('left', y_label, color='black')
            plot.addLegend(labelTextColor='black')
            plot.getViewBox().sigStateChanged.connect(self.show_details)
            layout.addWidget(plot)
            self.plots.append(plot)

    # ---- called by the measurement

    def clear(self, number_of_curves=1):
        """
        Removes all curves, for a new measurement.

        number_of_curves : int
            in the new measurement, to give each one its own color
        """
        self.number_of_curves = number_of_curves
        self.curves = []
        self.request_draw()

    def new_curve(self, name=''):
        """ The next points belong to a new curve. name : str, shown in the legends, '' to leave it out """
        color = pg.intColor(len(self.curves), hues=self.number_of_curves)
        self.curves.append(plot_curve(name, color, len(self.plots)))

    def new_point(self, *points):
        """
        Adds a point to the last curve.

        points : one (x, y) for each plot
            x and y are numbers, or arrays to add many points at once. nan leaves a gap in the line
        """
        self.curves[-1].add_points(points)
        self.request_draw()

    # ---- called by the window

    def set_log_scale(self, is_log_scale):
        """
        is_log_scale : bool
            True: absolute values on a logarithmic y axis, in all plots. Values of 0 leave a gap
        """
        self.is_log_scale = is_log_scale
        for plot in self.plots:
            plot.getAxis('left').setLogMode(y=is_log_scale)
            plot.getAxis('left').enableAutoSIPrefix(not is_log_scale)    # 10⁻⁹ instead of 0.001 (x1e-06)
            plot.enableAutoRange(y=True)
        self.draw_again(self.curves)

    # ---- drawing, only in the main thread

    def request_draw(self):
        if not self.is_draw_requested:
            self.is_draw_requested = True
            self.draw_requested.emit()

    def schedule_draw(self):
        self.draw_timer.start(max(0, round((self.next_draw_time - time.perf_counter()) * 1000)))

    def draw_again(self, curves):
        """ draws these curves again at once, also those that are finished """
        for curve in curves:
            curve.is_up_to_date = False
        self.draw_timer.start(0)

    def show_details(self):
        """ the user zooms or moves a plot: shows the points of long curves that are now in view """
        long_curves = [curve for curve in self.curves if self.is_long(curve.number_of_points)]
        if len(long_curves) > 0 and not self.is_drawing:    # drawing can also change the view, to fit new points
            self.draw_again(long_curves)

    def draw(self):
        self.is_draw_requested = False      # first, so that a point that arrives from now on asks for the next redraw
        self.is_drawing = True
        start = time.perf_counter()
        if self.drawn_curves is not self.curves:
            for plot in self.plots:
                plot.clear()
            self.drawn_curves = self.curves
        curves = list(self.drawn_curves)    # a copy: the measurement can add a curve meanwhile
        for curve in curves:
            if curve.is_up_to_date:
                continue
            if len(curve.lines) == 0:
                curve.lines = [plot.plot(pen=curve.color, name=curve.name or None) for plot in self.plots]
            data = curve.data[:, :curve.number_of_points]
            for plot, line, x, y in zip(self.plots, curve.lines, data[0::2], data[1::2]):
                line.setData(*self.points_to_draw(plot, x, y))
            curve.is_up_to_date = curve is not curves[-1]   # the last one can still get points
        for plot in self.plots:
            plot.viewport().repaint()       # at once, to know how long it takes
        end = time.perf_counter()
        # the shorter of the last two: a single long redraw, as of many curves at once, doesn't delay the next one
        draw_duration = min(end - start, self.last_draw_duration)
        self.last_draw_duration = end - start
        self.next_draw_time = end + draw_duration * (1 / self.drawing_share - 1)
        self.is_drawing = False

    def is_long(self, number_of_points):
        """ True if drawing only two points of each group makes a difference """
        return number_of_points >= 3 * self.number_of_groups

    def points_to_draw(self, plot, x, y):
        """
        Returns
        x, y : numpy arrays
            all points of a short curve. The lowest and highest point of each group of a long one
        """
        if self.is_log_scale:
            with np.errstate(divide='ignore'):
                y = np.log10(np.abs(y))
            y[np.isinf(y)] = np.nan
        view = plot.getViewBox()
        if self.is_long(len(x)) and not view.autoRangeEnabled()[0]:     # the user zoomed in: only what is in view
            left, right = view.viewRange()[0]
            in_view = np.flatnonzero((x >= left) & (x <= right))
            if len(in_view) > 0:
                # one more point on each side, for the lines that leave the plot
                shown = slice(max(in_view[0] - 1, 0), in_view[-1] + 2)
                x, y = x[shown], y[shown]
        if not self.is_long(len(x)):
            return x, y
        group_size = len(y) // self.number_of_groups
        grouped = group_size * self.number_of_groups
        groups = y[:grouped].reshape(self.number_of_groups, group_size)
        is_missing = np.isnan(groups)
        lowest = np.where(is_missing, np.inf, groups).argmin(axis=1)
        highest = np.where(is_missing, -np.inf, groups).argmax(axis=1)
        first_of_group = np.arange(0, grouped, group_size)
        after_groups = np.arange(grouped, len(y))   # the last points, left over by the division
        drawn = np.sort(np.concatenate([first_of_group + lowest, first_of_group + highest, after_groups]))
        return x[drawn], y[drawn]
