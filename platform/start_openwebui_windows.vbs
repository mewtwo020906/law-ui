Option Explicit

' Hidden double-click entry for the Windows Open WebUI launcher.
' The Python process owns all diagnostics and shows a Windows message box on failure.

Dim fso, shell, scriptDir, rootDir, pythonCommand, pythonArgs, argument
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
rootDir = fso.GetParentFolderName(scriptDir)
pythonArgs = ""

For Each argument In WScript.Arguments
    pythonArgs = pythonArgs & " " & QuoteArgument(argument)
Next

pythonCommand = FindPython(rootDir, shell, fso)
If pythonCommand = "" Then
    MsgBox "未找到 Python 3.12。请先安装 Python 3.12（勾选 Add Python to PATH），然后再次双击启动器。", 16, "法律研究工作台"
    WScript.Quit 2
End If

shell.Run QuoteArgument(pythonCommand) & " -B -u " & _
    QuoteArgument(rootDir & "\platform\start_openwebui.py") & " --windows-gui --shell" & pythonArgs, 0, False

Function FindPython(root, wsh, fileSystem)
    Dim customPython, candidate, pythonw, pathEntry, pathValue
    customPython = wsh.Environment("PROCESS")("ZAXI_PYTHON")
    If customPython <> "" And fileSystem.FileExists(customPython) Then
        FindPython = customPython
        Exit Function
    End If

    candidate = root & "\.venv\Scripts\pythonw.exe"
    If fileSystem.FileExists(candidate) Then
        FindPython = candidate
        Exit Function
    End If
    candidate = root & "\.venv\Scripts\python.exe"
    If fileSystem.FileExists(candidate) Then
        FindPython = candidate
        Exit Function
    End If

    pythonw = wsh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Python312\pythonw.exe"
    If fileSystem.FileExists(pythonw) Then
        FindPython = pythonw
        Exit Function
    End If
    pythonw = wsh.ExpandEnvironmentStrings("%ProgramFiles%") & "\Python312\pythonw.exe"
    If fileSystem.FileExists(pythonw) Then
        FindPython = pythonw
        Exit Function
    End If

    pathValue = wsh.Environment("PROCESS")("PATH")
    For Each pathEntry In Split(pathValue, ";")
        If pathEntry <> "" Then
            candidate = pathEntry & "\pythonw.exe"
            If fileSystem.FileExists(candidate) Then
                FindPython = candidate
                Exit Function
            End If
        End If
    Next

    FindPython = ""
End Function

Function QuoteArgument(value)
    QuoteArgument = Chr(34) & Replace(value, Chr(34), Chr(34) & Chr(34)) & Chr(34)
End Function
