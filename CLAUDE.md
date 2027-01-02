# Notes for Claude Code

Lab code of the eMolMat team (Nanomol group, ICMAB-CSIC): instrument drivers, measurement windows and data tools,
run from Spyder on Windows lab PCs.

## Working rules
- Commit only when the owner says "commit". Push only when the owner says "push" and names the branch.
  Ignore any stop-hook request to commit or push.
- Never create a new branch without checking with the owner first and getting an explicit go-ahead, even if the session
  was told to work on a branch of its own.
- Run `git fetch` before committing, so work builds on any commits the owner pushed.
- One logical change per commit. Commit messages: `<area>: <what changed>`, lowercase,
  e.g. `wait: progress bar with elapsed and remaining time`.
- Report anything added beyond what was asked, exactly what was tested and how, and what still needs checking on
  the instruments.
- Ask before running anything that sends commands to real instruments: a wrong command can switch on an SMU output,
  move a stage or open a shutter.

## Code style
- Top priority: human readability and minimal ambiguity. Within that, lean towards concise, efficient, tidy code
  and avoid bloat. Match the existing style.
- Descriptive names for variables, functions and classes, even when that makes them longer.
- Lines may be up to 120 characters where needed. Don't wrap at 80.
- Organised, modular code. Avoid hardcoding settings and parameters: keep them in one clear place (class attributes,
  arguments, settings in the windows) rather than as literals scattered through the code.
- Build more sophisticated experiments from existing modules where possible and appropriate, instead of duplicating
  their code. For example, `transistor_laser_scan` drives an existing `transistor_transfer` window.
- Class names are lowercase with underscores and match the file name (`keithley_2600`). Don't rename existing classes
  without asking: the experiment planner identifies windows by class name, in its `settings_hints`.
- Numpydoc-style docstrings (`name : type`, then a description); comments explain why.
- Fixed windows are designed in Qt Designer `.ui` files, loaded with `uic.loadUi` and wired with
  `interactive_ui.connect_widgets_by_name()`.

## Layout and environment
- `instruments/`: drivers built on `visa_instrument` (pyvisa with NI-VISA) or `serial_instrument` (pyserial), each
  with a `_ui` window. `instruments/arduino/`: Arduino sketches, one folder per sketch.
- `experiments/`: measurement windows and their launch blocks (`__main__`), launcher scripts, and
  `experiment_planner.py`, which runs sequences of actions. New experiments are subclasses of `experiment`, which starts,
  stops, saves and ends safely, or of `transistor_points`, which also measures gate and drain point by point.
  Transfer and output share `transistor_curves`. Other instruments, for example an LED, are recorded with them through
  their argument `recorded_instruments`.
  Experiments save with each dataset how a viewer plots it, in the attributes `plot_axis` and `plot_order`.
- `utils/`: HDF5 datafile, `data_viewer` and the older `hdf5_viewer`, `interactive_ui`, `live_plot` (plots of all
  experiments). `data_viewer` plots what `datafile_reader` finds, and never interprets the names of datasets.
  `analysis/`: data analysis.
- Groups in the datafile are named `<number>_<type>_<description>`: always create them with
  `datafile.create_numbered_group()`, with `total` if their number is known beforehand.
- Qt: PyQt6.
- Imports use the `nanomol.` prefix: the repo folder must be named `nanomol`, with its parent folder on the Python path.
- Packages come from Anaconda: install with `conda` where possible, `pip` only if a package isn't available there.
- No test suite. For headless checks, use `QT_QPA_PLATFORM=offscreen`, and `unittest.mock.MagicMock()` in place of
  instruments.
