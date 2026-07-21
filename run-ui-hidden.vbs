' duoref 서버 자동 부활 런처: 창 없이 run-ui-bg.cmd 실행 (schtasks 5분 주기용)
' 스크립트 위치 기준 상대 실행 -> 어느 경로에 설치해도 동작
Dim fso, dir
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
CreateObject("Wscript.Shell").Run """" & dir & "\run-ui-bg.cmd""", 0, False
