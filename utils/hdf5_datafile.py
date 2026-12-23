# -*- coding: utf-8 -*-
"""
Created on Thu Jun 15 10:24:22 2023

@author: deankos
"""

import datetime
import os
import h5py
from PyQt6 import QtCore, QtWidgets


class hdf5_datafile(h5py.File):
    """
    HDF5 file where the experiments save their data.

    All groups are named <number>_<type>_<description>, for example '012_transfer_sample A3 dark'. The number counts the
    groups within the same parent, in the order in which they were made. The names are for people: scripts find the type
    and the exact description in the attributes of each group.
    """

    structure_version = 2    # to increase when names or structure change. Files without this attribute are older
    first_number = 1
    default_digits = 3       # of the number, for groups made by the user: nobody knows how many there will be

    def __init__(self, filename, mode='r'):
        """
        filename : str
        mode : str, optional
            r: read only, file must exist
            r+: read/write, file must exist
            w: create file, truncate if exists
            w- or x: create file, fail if exists
            a: read/write if exists, create otherwise
        """
        super().__init__(filename, mode)
        if self.mode == 'r+' and len(self) == 0:    # h5py gives 'r+' for every file that can be written
            self.attrs['structure_version'] = self.structure_version

    def create_numbered_group(self, parent_group, group_type, description='', total=None):
        """
        Creates a group with the next number, and returns it.

        parent_group : h5py group, or the datafile for its root
        group_type : str
            for example the measurement type
        description : str, optional
        total : int, optional
            how many groups like this one parent_group will have, if it is known beforehand, as for the curves of a
            measurement. The numbers then have just the digits that they need: 1 to 9, or 01 to 12
        """
        first_parts = [name.split('_')[0] for name in parent_group]
        number = max([int(part) for part in first_parts if part.isdecimal()], default=self.first_number - 1) + 1
        number_of_digits = self.default_digits if total is None else len(str(total))
        description_in_name = description.strip().replace('/', '-')    # a / would create a group within a group
        parts = [str(number).zfill(number_of_digits), group_type, description_in_name]
        name = '_'.join([part for part in parts if part != ''])
        group = parent_group.create_group(name)
        for attribute, value in (('type', group_type), ('description', description), ('timestamp', self.timestamp())):
            group.attrs[attribute] = value
        return group

    def save(self):
        """ writes everything to the disk now, so that nothing is lost if Python or the computer stops """
        self.flush()
        self.write_to_disk()

    def write_to_disk(self):
        """ what flush() only gives to the operating system, which can keep it in memory for a while """
        os.fsync(self.id.get_vfd_handle())

    def timestamp(self):
        """ local date and time with the difference from UTC, e.g. '2026-12-23 14:04:36.123+01:00' """
        return datetime.datetime.now().astimezone().isoformat(sep=' ', timespec='milliseconds')


def choose_datafile(mode='a', parent=None):
    """
    Asks the user for a datafile, and opens it. The dialog starts in the folder of the last datafile. Needs a
    QApplication. Raises an error if the user cancels, or if the file can't be opened.

    mode : str, optional
        r: an existing file, read only
        a: a new file, or an existing one to add more measurements to it
    parent : QWidget, optional
        window that asks

    Returns
    datafile : hdf5_datafile
    """
    settings = QtCore.QSettings('nanomol', 'datafiles')    # Windows keeps them for each user, in the registry
    folder = settings.value('last_folder', '')
    if not os.path.isdir(folder):
        folder = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.DocumentsLocation)
    file_type = 'datafile (*.hdf5)'
    if mode == 'r':
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(parent, 'open datafile', folder, file_type)
    else:
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            parent, 'new datafile, or an existing one to continue it', os.path.join(folder, new_filename(folder)),
            file_type, options=QtWidgets.QFileDialog.Option.DontConfirmOverwrite)    # nothing is overwritten
    if filename == '':
        raise RuntimeError('No datafile was chosen.')
    if mode != 'r' and not filename.endswith('.hdf5'):
        filename += '.hdf5'
    try:
        datafile = hdf5_datafile(filename, mode)
    except OSError as error:
        raise RuntimeError('{} can\'t be opened: {}'.format(filename, error)) from error
    settings.setValue('last_folder', os.path.dirname(filename))
    return datafile


def new_filename(folder):
    """ returns a name that no file in folder has: today's date, or '2026-12-23_2.hdf5' if there is one already """
    date = str(datetime.date.today())
    filename, counter = date + '.hdf5', 1
    while os.path.exists(os.path.join(folder, filename)):
        counter += 1
        filename = '{}_{}.hdf5'.format(date, counter)
    return filename
