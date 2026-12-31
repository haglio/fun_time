' Rendered from [tool.haglio.launchers."launch_branch.vbs"] in pyproject.toml.
' Change the spec, then run  python -m app_support.launcher --write  in this
' folder: the suite fails on a launcher that differs from its spec.

Option Explicit

Dim fso, shell, root, app, interpreter, directory, arguments, base, updater, gates, held(), rebases, checkout, label, logPath, readyFile, exitedFlag, notePath, noteText, screenFolder, screenUp, imagesFolder

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
Decide
If shell.Environment("Process").Item("HAGLIO_LAUNCHER_DRY_RUN") = "1" Then
  Report
Else
  Launch
End If

Sub Decide()
  Dim index
  app = "Fun Time"
  If WScript.Arguments.Count = 0 Then
    Warn "There is nothing to run here on its own." & vbCrLf & vbCrLf & "An agent with a branch for you to look at leaves a ""Verify <branch>"" shortcut in this folder, and names it for you. Double-click that instead."
  End If
  checkout = WScript.Arguments(0)
  label = checkout
  logPath = fso.BuildPath(checkout, "state\launcher.log")
  readyFile = fso.BuildPath(checkout, "state\launcher.ready")
  exitedFlag = fso.BuildPath(checkout, "state\launcher.exited")
  notePath = fso.BuildPath(checkout, "state\branch_out_of_date.txt")
  screenFolder = fso.BuildPath(checkout, "state\launcher.screen")
  imagesFolder = fso.BuildPath(root, "state\launcher.screen\preview")
  arguments = "-m fun_time.branch_session """ & checkout & """"
  For index = 1 To WScript.Arguments.Count - 1
    Select Case LCase(WScript.Arguments(index))
      Case "--vr"
        app = "Fun Time VR"
        logPath = fso.BuildPath(checkout, "state\vr_launcher.log")
        readyFile = fso.BuildPath(checkout, "state\vr_launcher.ready")
        exitedFlag = fso.BuildPath(checkout, "state\vr_launcher.exited")
        notePath = fso.BuildPath(checkout, "state\branch_out_of_date.txt")
        screenFolder = fso.BuildPath(checkout, "state\vr_launcher.screen")
        imagesFolder = fso.BuildPath(root, "state\vr_launcher.screen\preview")
        arguments = arguments & " --vr"
      Case Else
        If index = 1 Then label = WScript.Arguments(index)
    End Select
  Next
  If Not fso.FolderExists(checkout) Then
    Warn "That branch's worktree is gone:" & vbCrLf & checkout & vbCrLf & vbCrLf & "It was probably deleted when the branch landed, in which case the work is already in Fun Time. This shortcut can be deleted."
  End If
  interpreter = fso.BuildPath(root, ".venv\Scripts\python.exe")
  directory = root
  base = root
  updater = fso.BuildPath(fso.GetParentFolderName(base), "app_support\.venv\Scripts\pythonw.exe")
  gates = Array(fso.BuildPath(base, ".git\production-update.turn"), fso.BuildPath(fso.GetParentFolderName(base), "origenerator\.git\production-update.turn"))
  rebases = RebaseFoldersOf(checkout)
End Sub

Sub Report()
  WScript.Echo "app: " & app
  WScript.Echo "checkout: " & checkout
  WScript.Echo "label: " & label
  WScript.Echo "interpreter: " & interpreter
  WScript.Echo "directory: " & directory
  WScript.Echo "arguments: " & arguments
  WScript.Echo "log: " & logPath
  WScript.Echo "ready: " & readyFile
  WScript.Echo "exited: " & exitedFlag
  WScript.Echo "note: " & notePath
  WScript.Echo "command: " & Command()
  WScript.Echo "asks first: " & AskFirst()
  WScript.Echo "update: " & Update()
  Dim gate
  For Each gate In gates
    WScript.Echo "gate: " & gate
  Next
  Dim rebase
  For Each rebase In rebases
    WScript.Echo "rebase: " & rebase
  Next
  WScript.Echo "loading screen: " & LoadingScreen()
  WScript.Echo "screen: " & screenFolder
  WScript.Echo "images: " & imagesFolder
End Sub

Sub Launch()
  If SafetyModeIsOn() Then Exit Sub
  If Not fso.FileExists(interpreter) Then
    Refuse app & "'s virtual environment is missing:" & vbCrLf & interpreter
  End If
  If HeKeptTheOtherCopy() Then Exit Sub
  ShowLoadingScreen
  CatchUp
  HoldGates
  logPath = FreeLog(logPath)
  Note logPath, "===== " & Now & " launch: " & Command()
  If fso.FileExists(readyFile) Then fso.DeleteFile readyFile
  If fso.FileExists(exitedFlag) Then fso.DeleteFile exitedFlag
  If fso.FileExists(notePath) Then fso.DeleteFile notePath
  StopIfCanceled
  shell.Run Command(), 0, False
  Say "started"
  ReleaseGates
  If Not Started() Then
    noteText = LastLinesOf(notePath, 20)
    If Len(noteText) > 0 Then
      Decline noteText & vbCrLf & "The full log is at:" & vbCrLf & logPath
    Else
      Refuse FailedStart()
    End If
  End If
  Say "ended"
End Sub

Function Command()
  Command = "cmd /c cd /d " & Quote(directory) & " && " & Quote(interpreter) & " " & arguments & " >> " & Quote(logPath) & " 2>&1 & type nul > " & Quote(exitedFlag) & " & type nul > " & Quote(fso.BuildPath(screenFolder, "ended"))
End Function

Function SafetyModeIsOn()
  SafetyModeIsOn = fso.FileExists(shell.Environment("Process").Item("USERPROFILE") & "\.haglio\safety_mode.json")
End Function

Function Quote(text)
  Quote = Chr(34) & text & Chr(34)
End Function

Sub Tell(message)
  Show message, True
End Sub

Sub Show(message, workOnThis)
  TakeDownLoadingScreen
  If OnTheCommandLine() Then
    WScript.Echo "dialog: " & message
  ElseIf Not ShownWithCopy(message, workOnThis) Then
    MsgBox message, vbCritical, app
  End If
End Sub

Function ShownWithCopy(message, workOnThis)
  Dim told
  Set told = shell.Environment("Process")
  told("HAGLIO_ALERT_TITLE") = app
  told("HAGLIO_ALERT_MESSAGE") = message
  If workOnThis Then
    told("HAGLIO_ALERT_WORK_ON_THIS") = "claude://code/new?folder=HAGLIO-ALERT-FOLDER&q=He%20pressed%20Work%20on%20this%20on%20an%20error%20window%20of%20Fun%20Time%2C%20titled%20%22HAGLIO-ALERT-TITLE%22.%20It%20said%3A%0A%0AHAGLIO-ALERT-MESSAGE%0A%0ALoad%20the%20debugging%20skill%20first.%20Find%20out%20why%20Fun%20Time%20showed%20it%2C%20from%20Fun%20Time%27s%20log%2C%20the%20file%20times%20on%20disk%20and%20the%20transcripts%20of%20the%20Claude%20sessions%20at%20work%20at%20that%20minute%3A%20most%20of%20these%20errors%20come%20from%20another%20session%27s%20script%2C%20preview%20or%20test%20run%2C%20so%20find%20which%20Claude%20session%20changed%20the%20thing%20and%20tell%20that%20session%20what%20it%20broke.%20Fix%20the%20cause%20in%20Fun%20Time%27s%20code%20only%20when%20no%20session%20did%20it%2C%20or%20do%20what%20the%20window%20asks%20of%20him%20wherever%20a%20session%20can.%20Tell%20him%20in%20one%20short%20message%20what%20you%20did%20and%20anything%20only%20he%20can%20do.%20Follow%20every%20law%20in%20~%2F.claude%2FCLAUDE.md%20and%20~%2F.claude%2Fengineering.md%20as%20any%20session%20does."
    told("HAGLIO_ALERT_WORK_ON_THIS_FOLDER") = root
  Else
    told("HAGLIO_ALERT_WORK_ON_THIS") = ""
  End If
  told("HAGLIO_ALERT_APP_ICON") = fso.BuildPath(root, "icon.ico")
  told("HAGLIO_ALERT_APP_ID") = "Haglio.Alert.bef0e10bfaaf767d"
  On Error Resume Next
  ShownWithCopy = shell.Run("powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand JABFAHIAcgBvAHIAQQBjAHQAaQBvAG4AUAByAGUAZgBlAHIAZQBuAGMAZQAgAD0AIAAnAFMAdABvAHAAJwAKAEEAZABkAC0AVAB5AHAAZQAgAC0AQQBzAHMAZQBtAGIAbAB5AE4AYQBtAGUAIABTAHkAcwB0AGUAbQAuAFcAaQBuAGQAbwB3AHMALgBGAG8AcgBtAHMALAAgAFMAeQBzAHQAZQBtAC4ARAByAGEAdwBpAG4AZwAKAFsAUwB5AHMAdABlAG0ALgBXAGkAbgBkAG8AdwBzAC4ARgBvAHIAbQBzAC4AQQBwAHAAbABpAGMAYQB0AGkAbwBuAF0AOgA6AEUAbgBhAGIAbABlAFYAaQBzAHUAYQBsAFMAdAB5AGwAZQBzACgAKQAKACQAYQBwAHAASQBjAG8AbgAgAD0AIAAkAGUAbgB2ADoASABBAEcATABJAE8AXwBBAEwARQBSAFQAXwBBAFAAUABfAEkAQwBPAE4ACgAkAHcAZQBhAHIAcwBUAGgAZQBBAHAAcABzAEkAYwBvAG4AIAA9ACAAJABhAHAAcABJAGMAbwBuACAALQBhAG4AZAAgACgAVABlAHMAdAAtAFAAYQB0AGgAIAAtAEwAaQB0AGUAcgBhAGwAUABhAHQAaAAgACQAYQBwAHAASQBjAG8AbgAgAC0AUABhAHQAaABUAHkAcABlACAATABlAGEAZgApAAoAaQBmACAAKAAkAHcAZQBhAHIAcwBUAGgAZQBBAHAAcABzAEkAYwBvAG4AKQAgAHsACgAgACAAQQBkAGQALQBUAHkAcABlACAALQBOAGEAbQBlAHMAcABhAGMAZQAgAEgAYQBnAGwAaQBvACAALQBOAGEAbQBlACAAVABhAHMAawBiAGEAcgAgAC0ATQBlAG0AYgBlAHIARABlAGYAaQBuAGkAdABpAG8AbgAgACcAWwBEAGwAbABJAG0AcABvAHIAdAAoACIAcwBoAGUAbABsADMAMgAuAGQAbABsACIALAAgAEMAaABhAHIAUwBlAHQAIAA9ACAAQwBoAGEAcgBTAGUAdAAuAFUAbgBpAGMAbwBkAGUAKQBdACAAcAB1AGIAbABpAGMAIABzAHQAYQB0AGkAYwAgAGUAeAB0AGUAcgBuACAAaQBuAHQAIABTAGUAdABDAHUAcgByAGUAbgB0AFAAcgBvAGMAZQBzAHMARQB4AHAAbABpAGMAaQB0AEEAcABwAFUAcwBlAHIATQBvAGQAZQBsAEkARAAoAHMAdAByAGkAbgBnACAAaQBkACkAOwAnAAoAIAAgAGkAZgAgACgAWwBIAGEAZwBsAGkAbwAuAFQAYQBzAGsAYgBhAHIAXQA6ADoAUwBlAHQAQwB1AHIAcgBlAG4AdABQAHIAbwBjAGUAcwBzAEUAeABwAGwAaQBjAGkAdABBAHAAcABVAHMAZQByAE0AbwBkAGUAbABJAEQAKAAkAGUAbgB2ADoASABBAEcATABJAE8AXwBBAEwARQBSAFQAXwBBAFAAUABfAEkARAApACAALQBsAHQAIAAwACkAIAB7ACAAJAB3AGUAYQByAHMAVABoAGUAQQBwAHAAcwBJAGMAbwBuACAAPQAgACQAZgBhAGwAcwBlACAAfQAKAH0ACgAkAHQAaQB0AGwAZQAgAD0AIAAkAGUAbgB2ADoASABBAEcATABJAE8AXwBBAEwARQBSAFQAXwBUAEkAVABMAEUACgAkAG0AZQBzAHMAYQBnAGUAIAA9ACAAJABlAG4AdgA6AEgAQQBHAEwASQBPAF8AQQBMAEUAUgBUAF8ATQBFAFMAUwBBAEcARQAKACQAdwBvAHIAawBPAG4AVABoAGkAcwAgAD0AIAAkAGUAbgB2ADoASABBAEcATABJAE8AXwBBAEwARQBSAFQAXwBXAE8AUgBLAF8ATwBOAF8AVABIAEkAUwAKAGkAZgAgACgAJAB3AG8AcgBrAE8AbgBUAGgAaQBzACkAIAB7AAoAIAAgACQAdwBvAHIAawBPAG4AVABoAGkAcwAgAD0AIAAkAHcAbwByAGsATwBuAFQAaABpAHMALgBSAGUAcABsAGEAYwBlACgAJwBIAEEARwBMAEkATwAtAEEATABFAFIAVAAtAFQASQBUAEwARQAnACwAIABbAHUAcgBpAF0AOgA6AEUAcwBjAGEAcABlAEQAYQB0AGEAUwB0AHIAaQBuAGcAKAAkAHQAaQB0AGwAZQApACkALgBSAGUAcABsAGEAYwBlACgACgAgACAAIAAgACcASABBAEcATABJAE8ALQBBAEwARQBSAFQALQBNAEUAUwBTAEEARwBFACcALAAgAFsAdQByAGkAXQA6ADoARQBzAGMAYQBwAGUARABhAHQAYQBTAHQAcgBpAG4AZwAoACQAbQBlAHMAcwBhAGcAZQApACkALgBSAGUAcABsAGEAYwBlACgACgAgACAAIAAgACcASABBAEcATABJAE8ALQBBAEwARQBSAFQALQBGAE8ATABEAEUAUgAnACwAIABbAHUAcgBpAF0AOgA6AEUAcwBjAGEAcABlAEQAYQB0AGEAUwB0AHIAaQBuAGcAKAAiACQAZQBuAHYAOgBIAEEARwBMAEkATwBfAEEATABFAFIAVABfAFcATwBSAEsAXwBPAE4AXwBUAEgASQBTAF8ARgBPAEwARABFAFIAIgApACkACgB9AAoAJABpAGMAbwBuACAAPQAgAFsAUwB5AHMAdABlAG0ALgBEAHIAYQB3AGkAbgBnAC4AUwB5AHMAdABlAG0ASQBjAG8AbgBzAF0AOgA6AEUAcgByAG8AcgAKACQAZgBvAHIAbQAgAD0AIABOAGUAdwAtAE8AYgBqAGUAYwB0ACAAUwB5AHMAdABlAG0ALgBXAGkAbgBkAG8AdwBzAC4ARgBvAHIAbQBzAC4ARgBvAHIAbQAKACQAZgBvAHIAbQAuAFQAZQB4AHQAIAA9ACAAJAB0AGkAdABsAGUACgAkAGYAbwByAG0ALgBGAG8AcgBtAEIAbwByAGQAZQByAFMAdAB5AGwAZQAgAD0AIAAnAEYAaQB4AGUAZABEAGkAYQBsAG8AZwAnAAoAJABmAG8AcgBtAC4ATQBhAHgAaQBtAGkAegBlAEIAbwB4ACAAPQAgACQAZgBhAGwAcwBlAAoAJABmAG8AcgBtAC4ATQBpAG4AaQBtAGkAegBlAEIAbwB4ACAAPQAgACQAZgBhAGwAcwBlAAoAJABmAG8AcgBtAC4AUwBoAG8AdwBJAGMAbwBuACAAPQAgACQAdwBlAGEAcgBzAFQAaABlAEEAcABwAHMASQBjAG8AbgAKAGkAZgAgACgAJAB3AGUAYQByAHMAVABoAGUAQQBwAHAAcwBJAGMAbwBuACkAIAB7ACAAJABmAG8AcgBtAC4ASQBjAG8AbgAgAD0AIABOAGUAdwAtAE8AYgBqAGUAYwB0ACAAUwB5AHMAdABlAG0ALgBEAHIAYQB3AGkAbgBnAC4ASQBjAG8AbgAgACQAYQBwAHAASQBjAG8AbgAgAH0ACgAkAGYAbwByAG0ALgBTAHQAYQByAHQAUABvAHMAaQB0AGkAbwBuACAAPQAgACcAQwBlAG4AdABlAHIAUwBjAHIAZQBlAG4AJwAKACQAZgBvAHIAbQAuAFQAbwBwAE0AbwBzAHQAIAA9ACAAJAB0AHIAdQBlAAoAJABmAG8AcgBtAC4AQQB1AHQAbwBTAGkAegBlACAAPQAgACQAdAByAHUAZQAKACQAZgBvAHIAbQAuAEEAdQB0AG8AUwBpAHoAZQBNAG8AZABlACAAPQAgACcARwByAG8AdwBBAG4AZABTAGgAcgBpAG4AawAnAAoAJABmAG8AcgBtAC4AUABhAGQAZABpAG4AZwAgAD0AIABOAGUAdwAtAE8AYgBqAGUAYwB0ACAAUwB5AHMAdABlAG0ALgBXAGkAbgBkAG8AdwBzAC4ARgBvAHIAbQBzAC4AUABhAGQAZABpAG4AZwAgADEAMgAKACQAcgBvAHcAcwAgAD0AIABOAGUAdwAtAE8AYgBqAGUAYwB0ACAAUwB5AHMAdABlAG0ALgBXAGkAbgBkAG8AdwBzAC4ARgBvAHIAbQBzAC4AVABhAGIAbABlAEwAYQB5AG8AdQB0AFAAYQBuAGUAbAAKACQAcgBvAHcAcwAuAEEAdQB0AG8AUwBpAHoAZQAgAD0AIAAkAHQAcgB1AGUACgAkAHIAbwB3AHMALgBDAG8AbAB1AG0AbgBDAG8AdQBuAHQAIAA9ACAAMgAKACQAcgBvAHcAcwAuAFIAbwB3AEMAbwB1AG4AdAAgAD0AIAAyAAoAJABpAGMAbwBuAEIAbwB4ACAAPQAgAE4AZQB3AC0ATwBiAGoAZQBjAHQAIABTAHkAcwB0AGUAbQAuAFcAaQBuAGQAbwB3AHMALgBGAG8AcgBtAHMALgBQAGkAYwB0AHUAcgBlAEIAbwB4AAoAJABpAGMAbwBuAEIAbwB4AC4ASQBtAGEAZwBlACAAPQAgACQAaQBjAG8AbgAuAFQAbwBCAGkAdABtAGEAcAAoACkACgAkAGkAYwBvAG4AQgBvAHgALgBTAGkAegBlAE0AbwBkAGUAIAA9ACAAJwBBAHUAdABvAFMAaQB6AGUAJwAKACQAaQBjAG8AbgBCAG8AeAAuAE0AYQByAGcAaQBuACAAPQAgAE4AZQB3AC0ATwBiAGoAZQBjAHQAIABTAHkAcwB0AGUAbQAuAFcAaQBuAGQAbwB3AHMALgBGAG8AcgBtAHMALgBQAGEAZABkAGkAbgBnACAAMAAsACAAMAAsACAAMQAyACwAIAAxADIACgAkAHMAYQBpAGQAIAA9ACAATgBlAHcALQBPAGIAagBlAGMAdAAgAFMAeQBzAHQAZQBtAC4AVwBpAG4AZABvAHcAcwAuAEYAbwByAG0AcwAuAEwAYQBiAGUAbAAKACQAcwBhAGkAZAAuAFQAZQB4AHQAIAA9ACAAJABtAGUAcwBzAGEAZwBlAAoAJABzAGEAaQBkAC4AQQB1AHQAbwBTAGkAegBlACAAPQAgACQAdAByAHUAZQAKACQAcwBhAGkAZAAuAE0AYQB4AGkAbQB1AG0AUwBpAHoAZQAgAD0AIABOAGUAdwAtAE8AYgBqAGUAYwB0ACAAUwB5AHMAdABlAG0ALgBEAHIAYQB3AGkAbgBnAC4AUwBpAHoAZQAgADQAOAAwACwAIAAwAAoAJABzAGEAaQBkAC4ATQBhAHIAZwBpAG4AIAA9ACAATgBlAHcALQBPAGIAagBlAGMAdAAgAFMAeQBzAHQAZQBtAC4AVwBpAG4AZABvAHcAcwAuAEYAbwByAG0AcwAuAFAAYQBkAGQAaQBuAGcAIAAwACwAIAAwACwAIAAwACwAIAAxADIACgAkAGIAdQB0AHQAbwBuAHMAIAA9ACAATgBlAHcALQBPAGIAagBlAGMAdAAgAFMAeQBzAHQAZQBtAC4AVwBpAG4AZABvAHcAcwAuAEYAbwByAG0AcwAuAEYAbABvAHcATABhAHkAbwB1AHQAUABhAG4AZQBsAAoAJABiAHUAdAB0AG8AbgBzAC4AQQB1AHQAbwBTAGkAegBlACAAPQAgACQAdAByAHUAZQAKACQAYgB1AHQAdABvAG4AcwAuAEYAbABvAHcARABpAHIAZQBjAHQAaQBvAG4AIAA9ACAAJwBSAGkAZwBoAHQAVABvAEwAZQBmAHQAJwAKACQAYgB1AHQAdABvAG4AcwAuAEQAbwBjAGsAIAA9ACAAJwBGAGkAbABsACcACgAkAG8AawAgAD0AIABOAGUAdwAtAE8AYgBqAGUAYwB0ACAAUwB5AHMAdABlAG0ALgBXAGkAbgBkAG8AdwBzAC4ARgBvAHIAbQBzAC4AQgB1AHQAdABvAG4ACgAkAG8AawAuAFQAZQB4AHQAIAA9ACAAJwBPAEsAJwAKACQAbwBrAC4ARABpAGEAbABvAGcAUgBlAHMAdQBsAHQAIAA9ACAAJwBPAEsAJwAKACQAYwBvAHAAeQAgAD0AIABOAGUAdwAtAE8AYgBqAGUAYwB0ACAAUwB5AHMAdABlAG0ALgBXAGkAbgBkAG8AdwBzAC4ARgBvAHIAbQBzAC4AQgB1AHQAdABvAG4ACgAkAGMAbwBwAHkALgBBAHUAdABvAFMAaQB6AGUAIAA9ACAAJAB0AHIAdQBlAAoAJABjAG8AcAB5AC4AVABlAHgAdAAgAD0AIAAnAEMAbwBwAHkAIABlAHIAcgBvAHIAIABtAGUAcwBzAGEAZwBlACcACgAkAGMAbwBwAHkALgBNAGkAbgBpAG0AdQBtAFMAaQB6AGUAIAA9ACAAJABjAG8AcAB5AC4ARwBlAHQAUAByAGUAZgBlAHIAcgBlAGQAUwBpAHoAZQAoAFsAUwB5AHMAdABlAG0ALgBEAHIAYQB3AGkAbgBnAC4AUwBpAHoAZQBdADoAOgBFAG0AcAB0AHkAKQAKACgATgBlAHcALQBPAGIAagBlAGMAdAAgAFMAeQBzAHQAZQBtAC4AVwBpAG4AZABvAHcAcwAuAEYAbwByAG0AcwAuAFQAbwBvAGwAVABpAHAAKQAuAFMAZQB0AFQAbwBvAGwAVABpAHAAKAAkAGMAbwBwAHkALAAgACIAQwBvAHAAaQBlAHMAIAB0AGgAaQBzACAAdwBpAG4AZABvAHcAJwBzACAAdABpAHQAbABlACAAYQBuAGQAIABtAGUAcwBzAGEAZwBlACwAIAByAGUAYQBkAHkAIAB0AG8AIABwAGEAcwB0AGUAIgApAAoAJABiAGEAYwBrACAAPQAgAE4AZQB3AC0ATwBiAGoAZQBjAHQAIABTAHkAcwB0AGUAbQAuAFcAaQBuAGQAbwB3AHMALgBGAG8AcgBtAHMALgBUAGkAbQBlAHIACgAkAGIAYQBjAGsALgBJAG4AdABlAHIAdgBhAGwAIAA9ACAAMQAwADAAMAAKACQAYgBhAGMAawAuAEEAZABkAF8AVABpAGMAawAoAHsACgAgACAAJABiAGEAYwBrAC4AUwB0AG8AcAAoACkACgAgACAAJABjAG8AcAB5AC4AVABlAHgAdAAgAD0AIAAnAEMAbwBwAHkAIABlAHIAcgBvAHIAIABtAGUAcwBzAGEAZwBlACcACgB9ACkACgAkAGMAbwBwAHkALgBBAGQAZABfAEMAbABpAGMAawAoAHsACgAgACAAWwBTAHkAcwB0AGUAbQAuAFcAaQBuAGQAbwB3AHMALgBGAG8AcgBtAHMALgBDAGwAaQBwAGIAbwBhAHIAZABdADoAOgBTAGUAdABUAGUAeAB0ACgAJAB0AGkAdABsAGUAIAArACAAIgBgAHIAYABuAGAAcgBgAG4AIgAgACsAIAAkAG0AZQBzAHMAYQBnAGUAKQAKACAAIAAkAGMAbwBwAHkALgBUAGUAeAB0ACAAPQAgACcAEycnAAoAIAAgACQAYgBhAGMAawAuAFMAdABvAHAAKAApAAoAIAAgACQAYgBhAGMAawAuAFMAdABhAHIAdAAoACkACgB9ACkACgAkAGIAdQB0AHQAbwBuAHMALgBDAG8AbgB0AHIAbwBsAHMALgBBAGQAZAAoACQAbwBrACkACgBpAGYAIAAoACQAdwBvAHIAawBPAG4AVABoAGkAcwApACAAewAKACAAIAAkAHcAbwByAGsAIAA9ACAATgBlAHcALQBPAGIAagBlAGMAdAAgAFMAeQBzAHQAZQBtAC4AVwBpAG4AZABvAHcAcwAuAEYAbwByAG0AcwAuAEIAdQB0AHQAbwBuAAoAIAAgACQAdwBvAHIAawAuAEEAdQB0AG8AUwBpAHoAZQAgAD0AIAAkAHQAcgB1AGUACgAgACAAJAB3AG8AcgBrAC4AVABlAHgAdAAgAD0AIAAnAFcAbwByAGsAIABvAG4AIAB0AGgAaQBzACcACgAgACAAKABOAGUAdwAtAE8AYgBqAGUAYwB0ACAAUwB5AHMAdABlAG0ALgBXAGkAbgBkAG8AdwBzAC4ARgBvAHIAbQBzAC4AVABvAG8AbABUAGkAcAApAC4AUwBlAHQAVABvAG8AbABUAGkAcAAoACQAdwBvAHIAawAsACAAIgBPAHAAZQBuAHMAIABhACAAbgBlAHcAIABzAGUAcwBzAGkAbwBuACAAaQBuACAAQwBsAGEAdQBkAGUAIABEAGUAcwBrAHQAbwBwACAAdwBpAHQAaAAgAHcAaABhAHQAIAB0AG8AIABsAG8AbwBrACAAaQBuAHQAbwAgAHQAeQBwAGUAZAAgAGkAbgAsACAAcgBlAGEAZAB5ACAAdABvACAAcwBlAG4AZAAiACkACgAgACAAJAB3AG8AcgBrAC4AQQBkAGQAXwBDAGwAaQBjAGsAKAB7AAoAIAAgACAAIABTAHQAYQByAHQALQBQAHIAbwBjAGUAcwBzACAAJAB3AG8AcgBrAE8AbgBUAGgAaQBzAAoAIAAgACAAIAAkAGYAbwByAG0ALgBDAGwAbwBzAGUAKAApAAoAIAAgAH0AKQAKACAAIAAkAGIAdQB0AHQAbwBuAHMALgBDAG8AbgB0AHIAbwBsAHMALgBBAGQAZAAoACQAdwBvAHIAawApAAoAfQAKACQAYgB1AHQAdABvAG4AcwAuAEMAbwBuAHQAcgBvAGwAcwAuAEEAZABkACgAJABjAG8AcAB5ACkACgAkAHIAbwB3AHMALgBDAG8AbgB0AHIAbwBsAHMALgBBAGQAZAAoACQAaQBjAG8AbgBCAG8AeAAsACAAMAAsACAAMAApAAoAJAByAG8AdwBzAC4AQwBvAG4AdAByAG8AbABzAC4AQQBkAGQAKAAkAHMAYQBpAGQALAAgADEALAAgADAAKQAKACQAcgBvAHcAcwAuAEMAbwBuAHQAcgBvAGwAcwAuAEEAZABkACgAJABiAHUAdAB0AG8AbgBzACwAIAAwACwAIAAxACkACgAkAHIAbwB3AHMALgBTAGUAdABDAG8AbAB1AG0AbgBTAHAAYQBuACgAJABiAHUAdAB0AG8AbgBzACwAIAAyACkACgAkAGYAbwByAG0ALgBDAG8AbgB0AHIAbwBsAHMALgBBAGQAZAAoACQAcgBvAHcAcwApAAoAJABmAG8AcgBtAC4AQQBjAGMAZQBwAHQAQgB1AHQAdABvAG4AIAA9ACAAJABvAGsACgAkAGYAbwByAG0ALgBBAGQAZABfAFMAaABvAHcAbgAoAHsAIAAkAGYAbwByAG0ALgBBAGMAdABpAHYAYQB0AGUAKAApACAAfQApAAoAJABmAG8AcgBtAC4ATwBwAGEAYwBpAHQAeQAgAD0AIAAwAAoAJABmAG8AcgBtAC4AUwBoAG8AdwAoACkACgAkAGYAbwByAG0ALgBIAGkAZABlACgAKQAKACQAZgBvAHIAbQAuAE8AcABhAGMAaQB0AHkAIAA9ACAAMQAKAFsAdgBvAGkAZABdACQAZgBvAHIAbQAuAFMAaABvAHcARABpAGEAbABvAGcAKAApAAoA", 0, True) = 0
  If Err.Number <> 0 Then ShownWithCopy = False
  On Error GoTo 0
End Function

Function OnTheCommandLine()
  OnTheCommandLine = LCase(fso.GetFileName(WScript.FullName)) = "cscript.exe"
End Function

Sub Refuse(message)
  Tell message
  WScript.Quit 1
End Sub

Sub Decline(message)
  Show message, False
  WScript.Quit 1
End Sub

Sub Warn(message)
  TakeDownLoadingScreen
  If OnTheCommandLine() Then
    WScript.Echo "warning: " & message
  Else
    MsgBox message, vbExclamation, app
  End If
  WScript.Quit 1
End Sub

Function AskFirst()
  AskFirst = Quote(interpreter) & " " & "-m fun_time.may_it_open"
End Function

Function HeKeptTheOtherCopy()
  shell.CurrentDirectory = directory
  HeKeptTheOtherCopy = (shell.Run(AskFirst(), 0, True) = 3)
End Function

Function Update()
  Update = Quote(updater) & " -m app_support.production_update --before-launch " & Quote(base)
End Function

Sub CatchUp()
  If Not fso.FileExists(updater) Then Exit Sub
  shell.Run "cmd /c " & Quote(Update() & " & type nul > " & Quote(fso.BuildPath(screenFolder, "updated"))), 0, False
  Do Until fso.FileExists(fso.BuildPath(screenFolder, "updated"))
    StopIfCanceled
    WScript.Sleep 100
  Loop
End Sub

Sub HoldGates()
  Dim index, waited
  waited = 0
  Do While Rebasing()
    If waited >= 900000 Then WScript.Quit 1
    StopIfCanceled
    WScript.Sleep 500
    waited = waited + 500
  Loop
  ReDim held(UBound(gates))
  For index = 0 To UBound(gates)
    If fso.FolderExists(fso.GetParentFolderName(gates(index))) Then
      waited = 0
      Do Until Holds(index)
        If waited >= 900000 Then WScript.Quit 1
        StopIfCanceled
        WScript.Sleep 500
        waited = waited + 500
      Loop
    End If
  Next
End Sub

Function Holds(index)
  On Error Resume Next
  Set held(index) = fso.OpenTextFile(gates(index), 1, True)
  Holds = (Err.Number = 0)
  Err.Clear
  On Error GoTo 0
End Function

Sub ReleaseGates()
  Dim index
  For index = 0 To UBound(held)
    If IsObject(held(index)) Then held(index).Close
  Next
End Sub

Function RebaseFoldersOf(folder)
  Dim gitFolder, stream, pointer
  gitFolder = fso.BuildPath(folder, ".git")
  If fso.FileExists(gitFolder) Then
    Set stream = fso.OpenTextFile(gitFolder, 1)
    If Not stream.AtEndOfStream Then pointer = stream.ReadLine
    stream.Close
    pointer = Trim(Replace(pointer, "gitdir:", ""))
    If InStr(pointer, ":") = 0 Then pointer = fso.BuildPath(folder, pointer)
    gitFolder = fso.GetAbsolutePathName(Replace(pointer, "/", "\"))
  End If
  RebaseFoldersOf = Array(fso.BuildPath(gitFolder, "rebase-merge"), fso.BuildPath(gitFolder, "rebase-apply"))
End Function

Function Rebasing()
  Dim folder
  Rebasing = False
  For Each folder In rebases
    If fso.FolderExists(folder) Then Rebasing = True
  Next
End Function

Function LoadingScreen()
  Dim gate
  LoadingScreen = Quote(updater) & " -m app_support.loading_screen"
  For Each gate In gates
    LoadingScreen = LoadingScreen & " " & Quote(fso.GetParentFolderName(fso.GetParentFolderName(gate)))
  Next
End Function

Sub ShowLoadingScreen()
  Dim name
  shell.Environment("Process").Item("HAGLIO_LOADING_SCREEN") = screenFolder
  shell.Environment("Process").Item("HAGLIO_LOADING_SCREEN_IMAGES") = imagesFolder
  shell.Environment("Process").Item("HAGLIO_LOADING_SCREEN_LINES") = "[""Updating Fun Time..."", ""Updating Origenerator...""]"
  If Not fso.FolderExists(fso.GetParentFolderName(screenFolder)) Then fso.CreateFolder fso.GetParentFolderName(screenFolder)
  If Not fso.FolderExists(screenFolder) Then fso.CreateFolder screenFolder
  For Each name In Array("shown.json", "taken", "started", "ended", "canceled", "updated")
    If fso.FileExists(fso.BuildPath(screenFolder, name)) Then fso.DeleteFile fso.BuildPath(screenFolder, name)
  Next
  If fso.FileExists(updater) And fso.FileExists(fso.BuildPath(imagesFolder, "images.json")) Then
    shell.Run LoadingScreen(), 1, False
    screenUp = True
  End If
End Sub

Sub StopIfCanceled()
  If fso.FileExists(fso.BuildPath(screenFolder, "canceled")) Then WScript.Quit 0
End Sub

Sub Say(flag)
  On Error Resume Next
  fso.CreateTextFile(fso.BuildPath(screenFolder, flag), True).Close
  Err.Clear
  On Error GoTo 0
End Sub

Sub TakeDownLoadingScreen()
  Dim waited
  If screenUp <> True Then Exit Sub
  screenUp = False
  Say "ended"
  waited = 0
  Do While fso.FileExists(fso.BuildPath(screenFolder, "shown.json")) And waited < 3000
    WScript.Sleep 100
    waited = waited + 100
  Loop
End Sub

Function FreeLog(preferred)
  Dim folder, candidate, index
  folder = fso.GetParentFolderName(preferred)
  If Not fso.FolderExists(folder) Then fso.CreateFolder folder
  For index = 1 To 9
    candidate = preferred
    If index > 1 Then
      candidate = fso.BuildPath(folder, fso.GetBaseName(preferred) & "-" & index & "." & fso.GetExtensionName(preferred))
    End If
    RollIfOversize candidate
    If CanAppend(candidate) Then
      FreeLog = candidate
      Exit Function
    End If
  Next
  FreeLog = preferred
End Function

Function CanAppend(path)
  Dim stream
  On Error Resume Next
  Set stream = fso.OpenTextFile(path, 8, True)
  CanAppend = (Err.Number = 0)
  If CanAppend Then stream.Close
  Err.Clear
  On Error GoTo 0
End Function

Sub RollIfOversize(path)
  On Error Resume Next
  If fso.FileExists(path) Then
    If fso.GetFile(path).Size > 1000000 Then
      If fso.FileExists(path & ".1") Then fso.DeleteFile path & ".1"
      fso.MoveFile path, path & ".1"
    End If
  End If
  Err.Clear
  On Error GoTo 0
End Sub

Sub Note(path, line)
  Dim stream
  On Error Resume Next
  Set stream = fso.OpenTextFile(path, 8, True)
  stream.WriteLine line
  stream.Close
  Err.Clear
  On Error GoTo 0
End Sub

Function Started()
  Dim waited
  waited = 0
  Started = False
  Do
    If fso.FileExists(readyFile) Then
      Started = True
      Exit Function
    End If
    If fso.FileExists(exitedFlag) Or waited >= 45000 Then Exit Function
    WScript.Sleep 250
    waited = waited + 250
  Loop
End Function

Function FailedStart()
  Dim tail
  FailedStart = app & " failed to start on " & label & "." & vbCrLf & vbCrLf & "See the full log at:" & vbCrLf & logPath
  tail = LastLinesOf(logPath, 15)
  If Len(tail) > 0 Then
    FailedStart = FailedStart & vbCrLf & vbCrLf & "Last lines of the log:" & vbCrLf & tail
  End If
End Function

Function LastLinesOf(path, count)
  Dim stream, body, lines, first, last, index
  LastLinesOf = ""
  If Not fso.FileExists(path) Then Exit Function
  Set stream = fso.OpenTextFile(path, 1)
  body = ""
  If Not stream.AtEndOfStream Then body = stream.ReadAll
  stream.Close
  lines = Split(Replace(body, vbCr, ""), vbLf)
  last = UBound(lines)
  Do While last >= 0
    If Trim(lines(last)) <> "" Then Exit Do
    last = last - 1
  Loop
  first = last - count + 1
  If first < 0 Then first = 0
  For index = first To last
    LastLinesOf = LastLinesOf & lines(index) & vbCrLf
  Next
End Function
