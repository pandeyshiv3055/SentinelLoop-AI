---
doc_id: SOP-LOITER-01
title: Loitering Guidelines
version: 1
rule_types: LOITERING_DETECTED
---

# Loitering Guidelines

## 3.1 Definition
A person visible in the monitored scene longer than the loitering threshold (default 10 seconds)
triggers a loitering detected alert with MEDIUM severity.

## 3.2 Normal Dwell
Queueing at reception, waiting for a lift or a scheduled shift change are normal reasons to dwell.
Such alerts are false alarms and should be disapproved with a short note.

## 3.3 Suspicious Dwell
Loitering near doors, cash points or storage areas for more than 60 seconds, or repeated visits by
the same person, is suspicious. Approve the alert and inform the security lead.

## 3.4 Threshold Tuning
During shift change the loitering threshold may be raised temporarily through the governed
rule change process. Rule changes always require manager approval.
