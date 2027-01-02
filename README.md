> **Copyright © 2023-2026 the nanomol authors. All rights reserved.**\
> This code is public so that it can be read. A licence is being prepared. Until then, please ask for permission before you use, change or share it: [open an issue](https://github.com/dean-nanomol/nanomol/issues/new) (issues are public) and mention @dean-nanomol.\
> Members of the Nanomol group can keep using the code for their work in the group.

Code repository of the eMolMat team in the Nanomol group at the Institute of Materials Science of Barcelona (ICMAB-CSIC): instrument drivers, measurement windows and data tools for electrical and optoelectronic measurements.

- [Getting started](#getting-started)
- [Running experiments](#running-experiments)
- [Reading the data](#reading-the-data)
- [Data analysis](#data-analysis)
- [Programming](#programming)

## Getting started
### Python
To run any of the code in this repository you need Python on your computer. The recommended way is to install the Anaconda Python distribution, which includes many packages for data analysis. Download a recent version from the following link and install it with the default settings:\
https://www.anaconda.com/download/success

This also installs Spyder and Jupyter Notebook, which should now appear among your installed programs. Jupyter Notebook is useful for interactive data analysis, while Spyder is best used for developing and running code for lab equipment.

A few packages are not included. Open the Anaconda Prompt (also installed with Anaconda), type these two lines one after the other, and follow the on-screen prompts:
```
conda install pyqtgraph pyserial
conda install -c conda-forge pyvisa
```
Other packages are installed in the same way. Use `pip` only if a package is not available through `conda`.

### Miniconda instead of Anaconda
Miniconda is a smaller alternative, if you prefer not to install the full Anaconda. It only has Python and `conda`, so Spyder and all packages are installed with the commands below. [Download it for Windows](https://repo.anaconda.com/miniconda/Miniconda3-latest-Windows-x86_64.exe), install it with the default settings, open the Anaconda Prompt and type these lines one after the other:
```
conda config --system --prepend channels conda-forge
conda config --system --remove channels defaults
conda create -n nanomol --override-channels -c conda-forge spyder-base pyqt6 pyqt6-webengine pyqtgraph pyserial pyvisa numpy scipy h5py matplotlib-base miniforge_console_shortcut
```
The first two lines make `conda` download packages from conda-forge. The third installs everything in an environment called `nanomol`. If it ever breaks, delete it with `conda env remove -n nanomol` and create it again.

From then on, open these two from the Start menu. They always use this environment, so there is nothing to activate:
- **Spyder 6 (nanomol)**
- the prompt with a name that ends in **(nanomol)**, to install other packages. For example, `conda install notebook` adds Jupyter Notebook.

Do not install the package `spyder`: on conda-forge it still brings PyQt5, and this code needs PyQt6. `spyder-base` is the same program without PyQt5. This changes with Spyder 6.2, which uses PyQt6.

If the computer had Anaconda before, its old settings can remain:
- `conda config --show channels` should list only `conda-forge`. If it also lists `defaults`, run `conda config --remove-key channels`.
- If the console of Spyder does not start, or uses another Python, choose the default in Tools -> Preferences -> Python interpreter.

### This repository
1. Install [GitHub Desktop](https://desktop.github.com/download/) and create a GitHub account.
2. In GitHub Desktop, look for this repository (`dean-nanomol/nanomol`) and clone it to your computer. Keep the name of its folder, `nanomol`: the code needs it.
3. Open Spyder, top menu bar -> Tools -> PYTHONPATH manager, and add the folder that contains `nanomol` to the list of paths. On Windows it is usually `C:\Users\...\Documents\GitHub`. This way Spyder knows where to look for the code of this repository.

### Lab computers
Computers connected to a Keithley also need [NI-VISA](https://www.ni.com/en/support/downloads/drivers/download.ni-visa.html). If it is connected by GPIB, they need the driver of the GPIB adapter as well, which is [NI-488.2](https://www.ni.com/en/support/downloads/drivers/download.ni-488-2.html) for those made by National Instruments.

## Running experiments
Open [experiments/experiment_launcher.py](/experiments/experiment_launcher.py) in Spyder and run it. It searches the instruments connected to the computer, so there are no addresses to type.

1. Tick the experiments that you want to use. Their instruments are ticked for you. If there is more than one possible instrument, a highlighted menu asks you to choose.
2. Tick any other instrument that you need, for example the multiplexer. "smu" is the Keithley that measures the sample, and "smu as LED driver" is a second one that powers an LED.
3. Press start, and choose a datafile: a new one, or an existing one to add more measurements to it.

What is greyed out needs an instrument that was not found. Switch it on, or close the program that is using it, and press "search again".

| Experiment | What it measures |
|---|---|
| transistor transfer | currents while the gate voltage is swept, one curve for each drain voltage |
| transistor output | currents while the drain voltage is swept, one curve for each gate voltage |
| current vs time | currents at constant voltages, which can be changed during the measurement |
| transistor laser scan | two transfers at each point of an XY grid, with the laser off and on. The scan can be repeated for a series of laser currents or delays |
| experiment planner | runs a list of the experiments above, except the laser scan, one after the other |

**When you finish**, close all windows, or the console. This turns the Keithley outputs off. If you close Spyder first, the instruments stay as they are, and an output can still be on.

### Settings
Many settings show an explanation when you hold the mouse over them. These matter most:

- **smu window**: current limit, measure ranges and nplc (duration of each reading: 1 is 20 ms). The current limit protects the sample, and is 100 µA unless you change it. The automatic ranges and nplc 1 suit most measurements. The window is locked while a measurement runs.
- **time per point**: from one point to the next. The window shows the minimum with the present settings. 0 measures as fast as possible.
- **wait before reading**: in each point, from the change of voltage to the reading. The default of 20 ms is right for most transistors. Use 100 ms for currents below 10 nA, or to compare the two directions of a loop.
- **wait before first point**: at the first voltages of each curve, because the current takes about 1 s to settle.

### LED and multiplexer
If you tick "smu as LED driver" or "multiplexer" in the launcher, transfer, output and current vs time say "also recording" and save their settings with each measurement. The LED is switched and measured together with the points of the transistor, so the light and the currents share the same times. Its pulses start with a point, last a whole number of points, and start again with each curve.

### Experiment planner
A plan is a list of groups. Each group has one or more actions, and can be repeated. An action is a measurement, a wait, or a change of the settings of an instrument: smu, LED or multiplexer. "load from window" copies the settings that you have in the window of the experiment.

All settings are checked before the plan starts. "save plan" and "load plan" keep plans as `.json` files.

## Reading the data
Measurements are saved in HDF5 files (`.hdf5`), which hold groups and datasets like folders and files. The launcher opens two viewers. The [data viewer](/utils/data_viewer.py) plots a measurement with one click, and shows each new one when it ends. The older [HDF5 viewer](/utils/hdf5_viewer.py) lets you choose any dataset by hand. You can also run each of them on its own in Spyder, to browse a file without changing it.

Each measurement is a group, with its number, its type and your description in the name:
```
001_transfer_sample A3 dark
    1_curve                      one for each drain voltage
        time
        set_V_GS                 voltage applied
        measured_V_GS            voltage and current measured
        measured_I_GS
        I_GS_at_limit            1 where the current limit held the voltage back, otherwise 0
        ...                      the same for DS
    2_curve
002_current_vs_time_sample A3    without curves: its datasets are directly in the group
003_plan_night run
    1_group_1_repeat_1
        1_transfer_sample A3
```
All voltages are in V, currents in A and times in s. Measurements with an LED also have `LED_output` (1 with the light on), `measured_I_LED` and `measured_V_LED`. The attributes of the measurement hold all settings of the experiment, of the Keithley, and of the LED and multiplexer if they were recorded. The attribute `status` says if it was completed, stopped, or ended by an error.

This plots all curves of a transfer:
```python
import h5py
import matplotlib.pyplot as plt

with h5py.File('2026-12-23.hdf5', 'r') as datafile:
    transfer = datafile['001_transfer_sample A3 dark']
    print(dict(transfer.attrs))    # all its settings
    for curve in transfer.values():
        label = 'V_DS = {} V'.format(curve.attrs['V_DS'])
        plt.semilogy(curve['measured_V_GS'][:], abs(curve['measured_I_DS'][:]), label=label)

plt.xlabel('V_GS [V]')
plt.ylabel('|I_DS| [A]')
plt.legend()
plt.show()
```

## Data analysis
If you are new to Python, take some time to familiarise yourself with its syntax, data structures, and most common packages. Here are some resources to get you started:
- https://pynative.com/python-exercises-with-solutions/ (includes a link to an [Online Code Editor](https://pynative.com/online-python-code-editor-to-execute-python-code/) to execute code in the browser)
- https://inventwithpython.com/pythongently/

A convenient way to analyse and plot data is to use Jupyter Notebooks with the Matplotlib package. Skip the installation sections of these tutorials, since you already installed everything through Anaconda:
- running Jupyter Notebooks: https://docs.jupyter.org/en/latest/running.html
- using Matplotlib to make plots in Jupyter Notebooks: https://www.geeksforgeeks.org/using-matplotlib-with-jupyter-notebook/

More about HDF5 files and the h5py package:
- https://docs.h5py.org/en/latest/quick.html
- https://pythonforthelab.com/blog/how-to-use-hdf5-files-in-python/

## Programming
If you are new to controlling instruments with Python, start with these video tutorials:
- [Programming scientific instruments in Python - Part 1](https://www.youtube.com/watch?v=XhUGKqORBGM)
- [Programming scientific instruments in Python - Part 2](https://www.youtube.com/watch?v=XR8fJh21wLs)

| Folder | Contents |
|---|---|
| [experiments](/experiments) | measurement windows, the experiment launcher and the experiment planner |
| [instruments](/instruments) | drivers of the instruments, most of them with a window, and `instrument_finder.py`, which searches them |
| [instruments/arduino](/instruments/arduino) | programs that run on the Arduino boards |
| [utils](/utils) | what the experiments share: datafile and its viewer, live plots, connection of windows to code |
| [analysis](/analysis) | data analysis |

Windows are designed with Qt Designer (`.ui` files). The documentation of each class and function is in the code. The rules for code style and commits are in [CLAUDE.md](/CLAUDE.md).

### Using an instrument in your own script
Every driver works without its window. This measures one point of a transistor, with the drain on channel a and the gate on channel b. **It applies voltages to the sample**:
```python
from nanomol.instruments.keithley_2600 import keithley_2600

smu = keithley_2600('USB0::0x05E6::0x2604::4101847::INSTR')
try:
    smu.set_current_limit('a', 1e-5)    # A
    smu.set_current_limit('b', 1e-6)
    smu.output_on('ab')                 # at 0 V
    readings = smu.measure_point({'a': -5, 'b': -10}, wait=0.02)
    current, voltage, at_limit = readings['a']
    print('I_DS = {} A'.format(current))
finally:
    smu.close()                         # turns the outputs off, also after an error
```
To find the address, run [instruments/instrument_finder.py](/instruments/instrument_finder.py). It lists all instruments connected to the computer.

### Adding an experiment
1. Design its window in Qt Designer.
2. Write a subclass of `experiment`, or of `transistor_points` if it measures gate and drain point by point. These take care of starting, stopping, saving and ending safely, so you mostly write the measurement itself. The documentation at the top of the class [experiment](/experiments/experiment.py) says what is needed. [wait.py](/experiments/wait.py) is the shortest example, and [current_vs_time.py](/experiments/current_vs_time.py) one with a transistor.
3. Add a line to `experiment_lines` in [experiment_launcher.py](/experiments/experiment_launcher.py).

### Adding an instrument
1. Write a driver as a subclass of `visa_instrument` (USB, GPIB or LAN) or `serial_instrument` (serial ports). For an Arduino, start from [serial_communication_template](/instruments/arduino/serial_communication_template) and use `arduino_instrument`.
2. Add the driver to `instrument_names` in [instrument_finder.py](/instruments/instrument_finder.py), so that it is found automatically.
3. Add a line to `instrument_lines` in [experiment_launcher.py](/experiments/experiment_launcher.py).
