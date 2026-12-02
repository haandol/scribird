# 화자 이름 매칭

참석자 이름, 힌트, 회의 정보는 로컬에서만 다룬다. AWS 작업에는 M4A와 화자 수·언어 설정만
전달하며, 이름이나 회의 정보는 업로드 파일과 AWS 명령에 넣지 않는다.

## 근거

`verified`로 확정할 수 있는 근거와 그때 쓰는 `method` 값은 다음과 같다.

1. **자기소개** (`self-identification`). 화자가 직접 이름을 밝힌다. 전사 오류로 이름이 조금
   달라도 참석자 후보 한 사람에게만 가까우면 그 사람으로 본다. 여러 명과 비슷하면 후보로 둔다.
2. **고유한 1인칭 역할·소속** (`first-person-context`). 힌트나 회의 맥락과 맞고 한 사람에게만
   해당하는 진술이다.
3. **반복되는 고유한 1인칭 맥락** (`first-person-context`). 여러 발화에서 반복되고 서로
   모순되지 않는다.
4. **반복된 호명-응답** (`address-response`). 누군가 한 사람을 이름으로 부르거나 질문한 직후
   같은 AWS 라벨이 그 부름에 답한다. 서로 다른 두 장면 이상에서 같은 라벨이 답해야 하고, 같은
   이름의 부름에 다른 라벨이 답한 장면이 있으면 안 된다. 장면은 각각 따로 부르고 답한 주고받음
   이다. 한 발화 안의 두 문장이나 한 번의 주고받음을 나눈 것은 한 장면이다. 부른 이름이 참석자
   후보 둘 이상에 맞으면(같은 이름, 성 없이 부른 이름) 후보로 둔다.
5. **사용자 확인** (`user-confirmed`).

이 밖의 `method`로 `verified`를 적거나, 근거가 하나뿐인 `address-response`를 `verified`로
적으면 병합 스크립트가 경고하고 후보로 내린다.

다음은 `candidate`까지만 쓴다.

- 한 장면뿐인 호명-응답
- 소거법: 다른 화자가 모두 확정되고 남은 한 사람
- 캘린더에 초대됐다는 사실

다음은 신원 근거가 아니다.

- 이름을 부른 발화: 부른 화자의 발화이므로, 부른 화자가 그 이름이라는 근거가 되지 않는다.
- 참석자·캘린더 목록 순서, AWS 라벨 번호, 최초 등장 순서, 발화량 순서

근거를 종합하는 판단은 에이전트가 한다. 근거끼리 모순되면 확정하지 않는다. `candidate`는 실제
이름으로 적용되지 않고 `Unknown N`을 유지한다. 후보의 `method`는 자유롭게 적되, 소거법은
`elimination`, 초대 여부는 `calendar-invite`처럼 근거를 알아볼 수 있게 적는다.

## 발화 살펴보기

긴 회의의 발화를 한 번에 전부 읽지 않는다. 먼저 라벨별 개요와 앞부분 발화를 본다.

```bash
jq -s '
  map(select(.aws_label != null))
  | group_by([.source, .aws_label])
  | map({source: .[0].source, aws_label: .[0].aws_label, count: length,
         first: (sort_by(.start) | .[:5] | map({start, text}))})
' ~/Documents/Scribird/<세션>/transcript.speakers.jsonl
```

그다음 참석자 이름, 자기소개 표현, 역할 힌트로 근거가 될 장면을 찾는다. 패턴의 이름은
실제 참석자 후보로 바꾼다.

```bash
jq -c 'select(.text | test("Alice|Bob|저는|제가|I.m|my name"; "i"))
  | {start, source, aws_label, text}' ~/Documents/Scribird/<세션>/transcript.speakers.jsonl
```

찾은 장면은 앞뒤 발화를 함께 읽는다. 호명-응답은 바로 다음 발화의 라벨이 핵심이다.

```bash
jq -s -c 'sort_by(.start) | .[] | select(.start >= 120 and .start <= 150)
  | {start, source, aws_label, text}' ~/Documents/Scribird/<세션>/transcript.speakers.jsonl
```

`aws_label`이 없는 발화는 이름 매칭 대상이 아니다. 근거가 부족한 라벨만 범위를 넓혀 더 읽는다.

## 로컬 계획 파일

세션 폴더의 `speaker-names.json`은 다음 구조를 쓴다. `meeting`은 배치 준비 2단계에서 고른 회의가
있을 때만 넣고, `title`과 예정 `start`·`end`를 함께 적는다. 결과 회의록과 리포트 머리에 남는다.

```json
{
  "meeting": {
    "title": "Weekly sync",
    "start": "2026-08-03T14:00",
    "end": "2026-08-03T14:30",
    "source": "calendar"
  },
  "participants": {
    "remote": [
      {
        "name": "Alice",
        "hints": ["product manager", "introduces herself as Alice"]
      },
      {
        "name": "Bob",
        "hints": ["backend engineer"]
      }
    ]
  },
  "matches": {
    "remote": {
      "spk_0": {
        "name": "Alice",
        "status": "verified",
        "method": "self-identification",
        "evidence": [
          {
            "start": 12.3,
            "text": "Hi, I'm Alice."
          }
        ]
      },
      "spk_1": {
        "name": "Bob",
        "status": "verified",
        "method": "address-response",
        "evidence": [
          {
            "start": 44.1,
            "text": "Bob, can you take the deployment?"
          },
          {
            "start": 310.6,
            "text": "Bob, what do you think?"
          }
        ]
      }
    }
  }
}
```

소스는 `remote`와 `me`, 상태는 `verified`와 `candidate`만 사용한다. 근거에는 세션 기준
시작 시각과 발화문을 하나 이상 넣는다. 호명-응답은 장면마다 부름과 응답 중 하나를 근거로
남긴다. 한 소스에서 같은 실제 이름을 여러 AWS 라벨에 `verified`로 적용하지 않는다.
이메일 주소는 어디에도 넣지 않는다. 이메일 주소인 이름은 병합이 건너뛰고, 다른 값에 섞인
주소는 산출물에서 가린다.

파일이나 일부 항목이 잘못돼도 병합은 실패하지 않는다. 사용할 수 있는 매칭만 적용되고,
나머지는 `Unknown N`으로 출력되며 문제 항목은 stderr와 리포트에 경고로 남는다.

## 사용자 확인

후보를 제시할 때는 이름, 원래 AWS 라벨, 근거 시각, 근거 발화를 함께 보여준다. 사용자가
확인하면 해당 항목을 `verified`, `method`를 `user-confirmed`로 바꾸고 원래 근거는 `evidence`에
그대로 둔다. 그런 다음 같은 AWS 결과로 병합만 다시 실행한다. 새 업로드나
새 Transcribe 작업은 필요하지 않다.
