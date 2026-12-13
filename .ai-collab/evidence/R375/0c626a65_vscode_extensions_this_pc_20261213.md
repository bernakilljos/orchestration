# R375 0c626a65 — 이 PC 실제 적용 확장·프로필 실측 (2026-12-13 20:5x · 읽기 전용)

remaining-12 판정 잔여 «실제 적용 확장/프로필·다른 PC는 미확인» 중 **이 PC** 부분. 다른 PC 작업 없음.

| 항목 | 결과 | 근거 |
|---|---|---|
| AUTO_DEV 전용 프로필 | [확인] 없음 | `code --list-extensions --profile AUTO_DEV` → `Profile 'AUTO_DEV' not found.` · `globalStorage/storage.json` userDataProfiles = [] |
| 설치 확장 | [확인] 32개 전부 기본 프로필 · 비활성 기록 0 | `code --list-extensions --show-versions` (아래 원문) · storage.json 에 disabled 키 없음 |
| 경량 설정 적용 방식 | [확인] 사용자 설정 키로만 (31키 차이 0 은 기존 인정) | `setup/templates/vscode-user-autodev.template.json` — 언어 기능·git·제안 끄기 · **확장 자체 비활성/프로필 분리는 구현 없음** |
| 결론 | 요구 «불필요한 확장 기본 OFF» 미충족 [확인] | 확장은 그대로 로드됨 (Pylance·GitLens·Jest·Quokka·Kubernetes·LiveShare 등). 설정 키 방식은 일부 기능만 멈춤 |

설치 확장 원문 (32):
afractal.node-essentials@1.1.0 anthropic.claude-code@2.1.346 be5invis.vscode-icontheme-nomo-dark@1.3.9 christian-kohler.path-intellisense@2.10.0 danielsanmedium.dscodegpt@3.24.91 dbaeumer.vscode-eslint@3.0.34 eamodio.gitlens@19.7.0 editorconfig.editorconfig@0.18.2 github.vscode-pull-request-github@0.174.0 idered.npm@1.7.4 ikasann-self.vscode-chat-gpt@1.2.0 meteorstudio.cursorcode@0.2.1 mikestead.dotenv@1.0.1 ms-ceintl.vscode-language-pack-ko@1.148.2026121217 ms-kubernetes-tools.vscode-kubernetes-tools@1.4.1 ms-python.debugpy@2026.6.0 ms-python.python@2026.14.0 ms-python.vscode-pylance@2026.4.1 ms-python.vscode-python-envs@1.46.0 ms-vscode.powershell@2025.4.0 ms-vscode.vscode-typescript-tslint-plugin@1.3.4 ms-vsliveshare.vsliveshare@1.1.122 msjsdiag.debugger-for-chrome@4.13.0 openai.chatgpt@26.1209.32027 openai.codex-audio@26.1209.41427 orta.vscode-jest@6.4.4 redhat.fabric8-analytics@1.1.1 redhat.vscode-yaml@2.0.0 visualstudioexptteam.intellicode-api-usage-examples@0.2.9 visualstudioexptteam.vscodeintellicode@1.3.2 wallabyjs.quokka-vscode@1.0.771 wix.vscode-import-cost@3.3.0

다음 (구현 후보 · 이번 커밋에서 하지 않음): 확장 OFF 는 사용자 실사용 확장을 끄는 변경이라 «기존 사용자 설정 보존» 계약과 충돌 — 프로필 분리(`code --profile`) 방식의 설계·사용자 결정이 먼저.
