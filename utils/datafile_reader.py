# -*- coding: utf-8 -*-
"""
Created on Fri Jan  1 21:00:00 2027

@author: deankos

Finds the curves in a datafile, and how to plot them. It works with any HDF5 file, because it knows no experiments and
doesn't interpret names. What to plot comes from the attributes that the experiments save with each dataset:

    plot_axis     'x' or 'y'
    plot_order    1 for the dataset that is plotted first on its axis, then 2, 3, ...
    unit

A curve is a group that holds datasets. Its datasets have one value for each point.
"""

import math
import h5py
import numpy as np

ROW_NUMBER = 'row number'       # offered as x together with the datasets, counts the points from 1


def get_class(group, name):
    """ returns h5py.Group or h5py.Dataset, without opening it. None if it is a link to something that doesn't exist """
    try:
        return group.get(name, getclass=True)
    except (KeyError, OSError, RuntimeError):
        return None


def get_subgroups(group):
    """ returns the groups within a group, in the order in which they were made if they have a timestamp """
    subgroups = [group[name] for name in group if get_class(group, name) is h5py.Group]
    return sorted(subgroups, key=lambda subgroup: str(subgroup.attrs.get('timestamp', '')))


def get_datasets(group):
    """ returns {name: dataset} of the datasets in a group """
    return {name: group[name] for name in group if get_class(group, name) is h5py.Dataset}


def has_datasets(group):
    return any(get_class(group, name) is h5py.Dataset for name in group)


def find_single_curve(group):
    """ returns the group itself if it is a curve, or the only curve within it, or None if there are several or none """
    while not has_datasets(group):
        subgroups = get_subgroups(group)
        if len(subgroups) != 1:
            return None
        group = subgroups[0]
    return group


def find_curves(group):
    """
    Returns the curves to show together for a group: all curves of an output, or the two transfers of a point in a laser
    scan. None of its subgroups can have more than one curve, and all curves have to start with the same x and y.

    Returns
    curves : dict
        {name: curve}, with the name of the subgroup that holds the curve. Empty if there is nothing to show together
    """
    curve = find_single_curve(group)
    if curve is not None:
        return {get_name(curve): curve}
    curves = {}
    for subgroup in get_subgroups(group):
        curve = find_single_curve(subgroup)
        if curve is None:
            return {}
        curves[get_name(subgroup)] = curve
    first_plots = {get_first_plot(curve) for curve in curves.values()}
    return curves if len(first_plots) == 1 else {}


def get_levels(group):
    """
    Returns the groups whose attributes belong to a group: itself, the ones down to its curve if it has only one, and
    then those that contain it, from the inside to the datafile.
    """
    curve = find_single_curve(group) or group
    levels = [curve]
    while levels[-1].name != '/':
        levels.append(levels[-1].parent)
    number_of_inner_levels = levels.index(group)
    return [*reversed(levels[:number_of_inner_levels + 1]), *levels[number_of_inner_levels + 1:]]


def get_name(group):
    """ returns the name of a group without those of the groups that contain it """
    return group.name.split('/')[-1]


def get_plot_choices(curve):
    """
    Returns
    x_names, y_names : lists of str
        datasets of a curve that can be plotted on each axis, in the order in which a viewer offers them. Every dataset
        is in both lists, first those with the label of the axis. Without any label for x, the row number comes first
    """
    labels = {}     # {name: (plot_axis, plot_order)}
    for name, dataset in get_datasets(curve).items():
        if dataset.ndim == 1 and dataset.dtype.kind in 'iufb':      # only numbers
            labels[name] = (dataset.attrs.get('plot_axis'), dataset.attrs.get('plot_order', math.inf))
    x_names, y_names = [sorted(labels, key=lambda name: (labels[name][0] != axis, labels[name][1])) for axis in 'xy']
    has_x = any(plot_axis == 'x' for plot_axis, _ in labels.values())
    x_names.insert(len(x_names) if has_x else 0, ROW_NUMBER)
    return x_names, y_names


def get_first_plot(curve):
    """ returns the names of x and y with which a viewer starts. y is '' if there is nothing to plot """
    x_names, y_names = get_plot_choices(curve)
    return x_names[0], (y_names[0] if y_names else '')


def read_points(curve, x_name, y_name):
    """
    Returns x and y of all points as numpy arrays of floats, or None if the curve doesn't have both datasets, or if one
    is longer than the other.
    """
    if y_name not in curve:
        return None
    y = curve[y_name][:].astype(float)
    if x_name == ROW_NUMBER:
        return np.arange(1., len(y) + 1), y
    if x_name not in curve or curve[x_name].shape != y.shape:
        return None
    return curve[x_name][:].astype(float), y


def get_unit(curve, name):
    return '' if name == ROW_NUMBER else format_value(curve[name].attrs.get('unit', ''))


def format_value(value):
    """ returns a number, text or array as text. Numbers have up to 10 digits: 0.3 instead of 0.30000000000000004 """
    if isinstance(value, bytes):
        return value.decode(errors='replace')
    if isinstance(value, (float, np.floating)):
        return '{:.10g}'.format(value)
    if isinstance(value, np.ndarray):
        return ', '.join(format_value(item) for item in value)
    return str(value)


def read_columns(dataset, largest_size=10**7, most_columns=1000):
    """
    Returns a dataset of any shape as the columns of a table. If it is larger than the optional arguments allow, or has
    more than two dimensions, only its shape.

    Returns
    columns : dict
        {text that distinguishes the columns of a dataset: numpy array or list}
    """
    if dataset.shape is None:       # a dataset without values
        return {'': []}
    if dataset.ndim > 2 or dataset.size > largest_size or (dataset.ndim == 2 and dataset.shape[1] > most_columns):
        return {'': ['{} values'.format(' x '.join(str(length) for length in dataset.shape))]}
    values = dataset[()]
    if dataset.ndim == 2:
        return {' [{}]'.format(number): column for number, column in enumerate(values.T)}
    return {'': values if dataset.ndim == 1 else [values]}


def find_differences(curves):
    """
    Returns what distinguishes these curves, such as 'V_GS = -5': their attributes that are not the same in all of them,
    except the timestamp, which is always different.

    curves : list of h5py groups

    Returns
    differences : list of str
        one for each curve, '' if there are no differences
    """
    attributes = [{name: format_value(value) for name, value in curve.attrs.items() if name != 'timestamp'}
                  for curve in curves]
    names = [name for name in attributes[0] if len({str(curve.get(name)) for curve in attributes}) > 1]
    return [', '.join('{} = {}'.format(name, curve.get(name, '')) for name in names) for curve in attributes]
