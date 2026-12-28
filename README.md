# Haushalt

A small tool for the Mac that keeps maintenance jobs, inspection dates and contract
cancellation deadlines from being forgotten. Its pages and messages are in German.

## Using it

It runs on macOS only. It needs Python 3.14 and Apple's Command Line Tools, both set up on
the computer beforehand. Names from macOS are given in German, as a German Mac shows them,
with the English name in brackets.

The program folder is the folder that holds this file, here `p-2611` in your home folder.

### Starting it with your own data

With the mouse:

1. Click the **Finder** in the Dock.
2. In the menu bar, click **Gehe zu** (Go), then **Benutzerordner** (Home).
3. Open the folder `p-2611`.
4. Double-click `install.command`. A window with text opens.

In the terminal: press **Cmd + Space**, type `Terminal`, press **Return**, then type these
two lines, each followed by **Return**:

    cd ~/p-2611
    ./install.command

Either way:

- macOS asks whether the tool may use your reminders (**Erinnerungen**). Allow it. It may
  also ask whether Terminal may use the desktop (**Schreibtisch**). Allow that too.
- When the text says `Fertig.`, you can close the window.
- On the desktop there is now a file **Haushalt**. Double-click it: your browser opens the
  wall planner. The file holds a key that only your account on this Mac can read, so open
  the planner with it. Typing the address into the browser shows only how to open it.
- If starting fails, the text says why, and whether the tool that was running before still
  runs.

From now on the tool starts by itself each time you log in. Do not move or rename the
program folder; if you do, start `install.command` once more.

### Ending it

With the mouse: open the folder `p-2611` as above and double-click `stop.command`.

In the terminal:

    cd ~/p-2611
    ./stop.command

Closing the browser does not end the tool. Ending it stops the reminding and removes the
file from the desktop. Your data stays. To start again, use `install.command`.

### Day to day

- **Add:** click **Neuer Eintrag** (or **Ersten Eintrag anlegen**), choose the kind, fill
  in the form, click **Speichern**. For a contract, the form shows the cancellation
  deadline before you save.
  - *Wartung* (maintenance) and *Prüftermin* (inspection date): the next date and how often
    it comes back, either counted from when you last did it or on a fixed rhythm.
  - *Kündigungsfrist* (cancellation deadline): when the contract ends, how long before that
    you have to cancel, and by how much it renews.
- **Be reminded:** the reminders appear in the list **Haushalt** in the app
  **Erinnerungen** (Reminders), also on your iPhone if it uses the same iCloud account. The
  first one comes 6 weeks (cancellation), 4 weeks (inspection) or 1 week (maintenance)
  ahead, then every week, and daily in the last week and after. You can change the number
  of days for each entry.
- **Tick off:** on the iPhone tick the reminder, or on the wall planner click the entry and
  then **Abhaken**. The next date follows. For a contract this means: decided for this
  term.
- **Cancelled a contract:** click it, then **Gekündigt**. It leaves the planner for good.
- **Change or delete:** click the entry, change the fields and **Speichern**, or
  **Löschen**. Deleting also removes that entry's reminders.
- **Ticked by mistake:** for maintenance and inspections, click the entry and set the date
  back. For a contract, click it, tick **Letztes Abhaken zurücknehmen** and click
  **Speichern**. A contract that does not renew and is ticked off stands below the planner
  under **Abgehakt, ohne weiteren Termin**.
- **Colours:** red is overdue, yellow is due in 14 days or less. **Frist verpasst** means a
  cancellation deadline has passed; it stays until you tick it off. What has been overdue
  since before this month stands above the planner, with its date.
- **Once a month** a reminder "Haushalt läuft" tells you the tool is running and what comes
  next. If it stops coming, open the planner; if the browser shows an error, start
  `install.command` again.
- **A message at the top of the page** says what is wrong, for instance that the tool may
  not use your reminders: open **Systemeinstellungen** (System Settings), then
  **Datenschutz & Sicherheit** (Privacy & Security), then **Erinnerungen** (Reminders), and
  switch it on.
- Do not edit the last line of a reminder's text, the one starting `haushalt-tool://`. The
  tool recognises its reminders by it.

### Where the program and your data are

- **The program** is in the folder `p-2611`. GitHub holds a copy of the program.
- **Your data** is the file `data.json` in `~/Library/Application Support/haushalt/`. To
  see it: in the Finder, **Gehe zu** (Go), **Gehe zum Ordner …** (Go to Folder), paste that
  path, press **Return**. GitHub does **not** hold your data.
- **A copy of your data** is made after every change in **iCloud Drive**, folder
  `haushalt`, once there is something entered. It is a file like `data-1a2b3c4d.json`; each
  installation writes its own and never writes over another's. It holds the latest state,
  not a history.

### Moving your data back, for instance to a new Mac

First wait until iCloud Drive shows the folder `haushalt` with your file. If the tool is
already running here, end it first (`stop.command`).

With the mouse:

1. In the **Finder**, click **Gehe zu** (Go), then **Gehe zum Ordner …** (Go to Folder),
   type `~/Library/Application Support` and press **Return**.
2. If there is no folder `haushalt`, click **Ablage** (File), **Neuer Ordner** (New
   Folder), type `haushalt` and press **Return**.
3. Open the folder `haushalt`. If it holds a file `data.json`, drag it to the **Papierkorb**
   (Trash) in the Dock.
4. Click **Gehe zu** (Go), then **iCloud Drive**, and open the folder `haushalt`. If there
   are several files, click **Darstellung** (View), **als Liste** (as List), and take the
   one with the latest **Änderungsdatum** (Date Modified).
5. Click that file once, then **Bearbeiten** (Edit), **Kopieren** (Copy).
6. Go to the folder of step 1 again, open `haushalt`, then click **Bearbeiten** (Edit),
   **Einsetzen** (Paste).
7. Click the pasted file once, press **Return**, type `data.json` and press **Return**.
8. Double-click `install.command` in the program folder.

In the terminal:

    ~/p-2611/stop.command
    mkdir -p ~/Library/Application\ Support/haushalt
    cd ~/Library/Mobile\ Documents/com~apple~CloudDocs/haushalt
    ls -t

The first name `ls -t` shows is the latest file. Copy it, with its name in place of
`data-1a2b3c4d.json`, and start the tool:

    cp data-1a2b3c4d.json ~/Library/Application\ Support/haushalt/data.json
    ~/p-2611/install.command

On a new Mac the tool may make a new list **Haushalt** in Erinnerungen. You can delete the
old one there by hand.

### Changing the program

A change begins in Claude Code, opened in this folder, with `/devloop:start-work`. It asks
what the change is to be. In the terminal:

    cd ~/p-2611
    claude

then type `/devloop:start-work` and press **Return**.

### What it does not do

- No vaccinations, waste collection or birthdays.
- It does not read contracts or photos; you type the dates in.
- It is for one person. You cannot add entries on the iPhone, only tick them off, and there
  is no version on the web.
- It keeps no history of what was done.
- There is no one-off entry without a repeat, no undo for a tick and no "sync now" button.
  It checks your reminders every five minutes and after each change on the page.
- While the Mac is off or asleep, a reminder does not ring again; it stays on the iPhone as
  overdue.
- Its dates are calendar arithmetic, not legal advice. Check your contract.
- If you restore an older copy of your data, reminders made since then stay in the list;
  delete them by hand.
