#!/usr/bin/env python3
"""스킬 진입점과 단계별 참조의 실행 계약을 검사한다."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import merge_speakers  # noqa: E402

SKILL_TEXT = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
BATCH_TEXT = (SKILL_DIR / "references" / "batch-job.md").read_text(encoding="utf-8")
MERGE_TEXT = (SKILL_DIR / "references" / "merge-review.md").read_text(encoding="utf-8")
NAME_TEXT = (SKILL_DIR / "references" / "speaker-name-matching.md").read_text(
    encoding="utf-8"
)
ALL_INSTRUCTIONS = "\n".join((SKILL_TEXT, BATCH_TEXT, MERGE_TEXT, NAME_TEXT))


class SkillPathTests(unittest.TestCase):
    def test_entrypoint_stays_small_and_routes_to_stage_specific_references(self) -> None:
        """항상 로드되는 진입점은 경계와 라우팅만 유지해야 한다."""
        self.assertLessEqual(len(SKILL_TEXT.split()), 500)
        self.assertIn("references/batch-job.md", SKILL_TEXT)
        self.assertIn("references/merge-review.md", SKILL_TEXT)
        self.assertIn("AWS 명령을 실행하기 전에", SKILL_TEXT)

    def test_bundled_commands_use_the_absolute_skill_directory(self) -> None:
        """작업 디렉터리가 저장소 루트여도 스크립트를 찾을 수 있어야 한다."""
        self.assertIn(
            "미리 존재하는 환경",
            SKILL_TEXT,
        )
        for script in ("run_transcribe.py", "merge_speakers.py"):
            self.assertIn(f'"$SKILL_DIR/scripts/{script}"', ALL_INSTRUCTIONS)
            self.assertNotIn(f"/usr/bin/python3 scripts/{script}", ALL_INSTRUCTIONS)

    def test_skill_requires_batch_s3_and_explicit_consent(self) -> None:
        """스킬은 AWS·S3 경계를 승인 전에 숨기면 안 된다."""
        self.assertIn("AWS CLI 자격 증명과 명시된 리전", BATCH_TEXT)
        self.assertIn("S3에 임시 저장", BATCH_TEXT)
        self.assertIn("먼저 `--yes` 없이", SKILL_TEXT)
        self.assertIn("확인받은 뒤에만 같은 명령에 `--yes`", BATCH_TEXT)
        self.assertIn("S3 쓰기나 작업 생성은 하지 않는다", BATCH_TEXT)

    def test_streaming_path_is_not_supported(self) -> None:
        self.assertNotIn("stream_transcribe.py", SKILL_TEXT)
        self.assertFalse((SKILL_DIR / "scripts" / "stream_transcribe.py").exists())
        self.assertFalse((SKILL_DIR / "scripts" / "awsstream").exists())

    def test_skill_collects_names_locally_and_falls_back_to_unknown(self) -> None:
        self.assertIn("참석자 수와 이름을 묻는다", BATCH_TEXT)
        self.assertIn("로컬 매칭에만 사용", BATCH_TEXT)
        self.assertIn("AWS 명령이나 업로드 파일에 넣지", BATCH_TEXT)
        self.assertIn("`Unknown 1`부터 표시", BATCH_TEXT)
        self.assertIn("references/speaker-name-matching.md", SKILL_TEXT)

    def test_name_matching_problems_do_not_abort_the_merge(self) -> None:
        self.assertIn("일부 항목이 누락되거나 충돌해도 병합은 계속", MERGE_TEXT)
        self.assertIn("적용되지 않은 화자가 `Unknown N`", MERGE_TEXT)


class CalendarContractTests(unittest.TestCase):
    """Calendar data fills in participants but never becomes identity or upload content."""

    def test_calendar_is_consulted_before_asking_the_user(self) -> None:
        self.assertLess(
            BATCH_TEXT.index("### 캘린더를 먼저 본다"),
            BATCH_TEXT.index("### 사용자에게 묻는다"),
        )
        self.assertIn("캘린더로 정하지 못한 부분만", BATCH_TEXT)

    def test_lookup_is_read_only_and_limited_to_the_recording_window(self) -> None:
        self.assertIn("이 시간대만 넘겨", BATCH_TEXT)
        self.assertIn("전사나 오디오를 넘기지 않고, 일정을\n   만들거나 고치지 않는다", BATCH_TEXT)
        self.assertIn("파일 수정 시각은 쓰지 않는다", BATCH_TEXT)

    def test_missing_calendar_access_is_not_created_and_does_not_block(self) -> None:
        self.assertIn("로그인·자격 증명·OS 권한을 요청하지 않는다", BATCH_TEXT)
        self.assertIn('"사용자에게 묻는다"로 넘어간다', BATCH_TEXT)

    def test_only_one_majority_overlap_event_is_picked_automatically(self) -> None:
        self.assertIn("녹음 시간의 절반 이상과\n   겹치는 일정이 하나뿐이면", BATCH_TEXT)
        self.assertIn("없거나 여럿이면", BATCH_TEXT)
        self.assertIn("종일 일정과 사용자가 거절한 일정을 뺀다", BATCH_TEXT)

    def test_attendee_pool_excludes_self_decliners_and_resources(self) -> None:
        self.assertIn("기기 사용자 본인, 거절한 사람, 회의실·장비 같은 리소스를 뺀다", BATCH_TEXT)
        self.assertIn("후보 수를 2~30에 맞춰", BATCH_TEXT)

    def test_calendar_choice_is_shown_with_the_upload_plan(self) -> None:
        self.assertIn("5단계 승인 메시지에 전송 계획과 함께", BATCH_TEXT)
        self.assertIn("사용자가 고치면 사용자가 준 정보를 따른다", BATCH_TEXT)

    def test_calendar_details_stay_local_and_emails_stay_out_of_outputs(self) -> None:
        self.assertIn("이메일 주소는 어떤 산출물에도 적지 않는다", SKILL_TEXT)
        self.assertIn("회의 정보는 로컬 매칭에만 사용하고\nAWS 명령이나 업로드 파일에 넣지", BATCH_TEXT)

    def test_invitation_and_elimination_are_never_verified_evidence(self) -> None:
        candidate_only = NAME_TEXT[
            NAME_TEXT.index("다음은 `candidate`까지만") : NAME_TEXT.index("다음은 신원 근거가 아니다")
        ]
        self.assertIn("캘린더에 초대됐다는 사실", candidate_only)
        self.assertIn("소거법", candidate_only)
        self.assertIn("한 장면뿐인 호명-응답", candidate_only)

    def test_repeated_address_response_needs_two_consistent_scenes(self) -> None:
        self.assertIn("서로 다른 두 장면 이상에서 같은 라벨이 답해야 하고", NAME_TEXT)
        self.assertIn("다른 라벨이 답한 장면이 있으면 안 된다", NAME_TEXT)
        self.assertIn("한 번의 주고받음을 나눈 것은 한 장면이다", NAME_TEXT)
        self.assertIn("후보 둘 이상에 맞으면", NAME_TEXT)
        self.assertIn("부른 화자가 그 이름이라는 근거가 되지 않는다", NAME_TEXT)

    def test_documented_verified_methods_match_the_merge_script(self) -> None:
        """The agent writes `method`; the script downgrades anything it does not list."""
        verified_section = NAME_TEXT[
            NAME_TEXT.index("`verified`로 확정할 수 있는") : NAME_TEXT.index("다음은 `candidate`까지만")
        ]
        documented = set(re.findall(r"\(`([a-z-]+)`\)", verified_section))
        self.assertEqual(documented, set(merge_speakers.VERIFIED_METHODS))
        self.assertIn("`method`를 `user-confirmed`로", NAME_TEXT)

    def test_direct_os_calendar_access_is_ruled_out(self) -> None:
        for path in ("osascript", "EventKit", "icalBuddy", "~/Library/Calendars"):
            self.assertIn(path, BATCH_TEXT)
        self.assertIn("셸로\n캘린더에 직접 접근하지 않는다", BATCH_TEXT)

    def test_prior_upload_approval_does_not_cover_calendar_choices(self) -> None:
        self.assertIn("그 승인에 없었다면 새 범위", SKILL_TEXT)
        self.assertIn("그 승인에 없었다면 새 실행 범위다", BATCH_TEXT)


if __name__ == "__main__":
    unittest.main()
