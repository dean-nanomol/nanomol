# -*- coding: utf-8 -*-
"""
Created on Tue Aug 22 16:53:20 2023

@author: deankos
"""

from PyQt6 import QtWidgets

class interactive_ui(QtWidgets.QWidget):
    """
    Generic class for interactive ui containing (double)spinbox, lineedit, combobox, radiobutton. A window that shows
    messages needs a label named message_label, with word wrap.
    """
    
    def __init__(self):
        super().__init__()
    
    def connect_widgets_by_name(self):
        """
        Looks for doublespinbox, spinbox, lineedit, combobox, radiobutton, and connects them to attributes.
        Should be called after a ui has been created, for example through uic.loadUi().
        To be found and connected each item must end in: _QItemType. Case insensitive.
        Creates a class attribute with the same name and connects it to the ui item.
        Example: a spinbox called 'counter_spinbox' will create an attribute 'counter' connected to the spinbox.
        The radio buttons of one attribute need a group box named after it, and each has its value in its name.
        Example: 'mode_loop_radiobutton' and 'mode_one_way_radiobutton' in the group box 'mode_groupbox' will create an
        attribute 'mode', with value 'loop' or 'one_way'.
        connected_widgets is a dictionary of all widget-attribute pairs connected by the method.
        """
        ui_items = {key:value for key, value in vars(self).items() }
        # .items() returns dict view object, so vars(self) needs copying to be modified while iterating
        self.connected_widgets = {}  # dict with widget_item:attr_name pairs to be connected
        for widget_name, widget_item in ui_items.items():
            # check variable names and find those that match QWidget types
            widget_name_parsed = widget_name.rsplit(sep='_', maxsplit=1)
            widget_type = widget_name_parsed[-1].lower()
            if widget_type in ['doublespinbox', 'spinbox', 'lineedit', 'combobox']:
                attr_name = widget_name_parsed[0]
                if widget_type in ['doublespinbox', 'spinbox']:
                    attr_value = widget_item.value()
                    widget_item.valueChanged.connect(self.update_attribute)
                elif widget_type in ['lineedit']:
                    attr_value = widget_item.text()
                    widget_item.textChanged.connect(self.update_attribute)
                elif widget_type in ['combobox']:
                    attr_value = widget_item.currentText()
                    widget_item.currentTextChanged.connect(self.update_attribute)
                setattr(self, attr_name, attr_value)
                self.connected_widgets[widget_item] = attr_name
            elif widget_type == 'groupbox':
                attr_name = widget_name_parsed[0]
                for radiobutton in widget_item.findChildren(QtWidgets.QRadioButton):
                    if radiobutton.objectName().startswith(attr_name + '_'):
                        self.connected_widgets[radiobutton] = attr_name
                        radiobutton.toggled.connect(self.update_attribute)
                        if radiobutton.isChecked():
                            setattr(self, attr_name, self.radiobutton_value(radiobutton))
                
    def update_attribute(self):
        """
        Check sending widget and update corresponding attribute.
        """
        sending_widget = self.sender()
        attr_name = self.connected_widgets[sending_widget]
        if isinstance(sending_widget, (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox) ):
            attr_value = sending_widget.value()
        elif isinstance(sending_widget, QtWidgets.QLineEdit):
            attr_value = sending_widget.text()
        elif isinstance(sending_widget, QtWidgets.QComboBox):
            attr_value = sending_widget.currentText()
        elif isinstance(sending_widget, QtWidgets.QRadioButton):
            if not sending_widget.isChecked():
                return      # the one that is checked now sends its value
            attr_value = self.radiobutton_value(sending_widget)
        setattr(self, attr_name, attr_value)

    def radiobutton_value(self, radiobutton):
        """ 'mode_one_way_radiobutton' of the attribute 'mode' -> 'one_way' """
        name = radiobutton.objectName().rsplit('_', maxsplit=1)[0]
        return name.removeprefix(self.connected_widgets[radiobutton] + '_')

    def get_settings(self):
        """ returns the attributes connected to widgets, as {attribute name: value} """
        return {attr_name: getattr(self, attr_name) for attr_name in self.connected_widgets.values()}

    def show_message(self, text):
        """
        Shows text, for example an error, in the message_label of the window, or hides the label if text is ''. Qt
        doesn't make a window taller when a word-wrapped label needs more lines, and squeezes the other widgets instead,
        so the window is made taller here by the height the label lacks.
        """
        self.message_label.setText(text)
        self.message_label.setVisible(text != '')
        missing_height = self.message_label.heightForWidth(self.message_label.width()) - self.message_label.height()
        if missing_height > 0:
            window = self.window()
            window.resize(window.width(), window.height() + missing_height)
