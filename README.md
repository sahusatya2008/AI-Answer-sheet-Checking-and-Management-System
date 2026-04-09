# AI Answer Sheet Checker

This repository contains a Python-first microservice implementation of an AI answer sheet checker with:

- admin-managed login for students, teachers, and administrators
- separate services for OCR, semantics, evaluation, marking, feedback, plagiarism, and audit
- page-wise admin workflows for student, teacher, class, exam, question paper, and answer-sheet management
- teacher workspaces for assigned exams, student rosters, PDF review, evaluation, save, and release
- student views for assigned exams, attempted vs not attempted status, and released AI reports
- a master launcher that installs dependencies, kills old project processes, auto-heals common startup issues, and starts the full system

## Run Everything

```bash
python3 master_run.py
```

The master launcher will:

1. create `.venv` if needed
2. install the required dependencies
3. kill existing project processes on the configured ports
4. initialize the database and demo data
5. start every microservice
6. health-check each service and retry common failures automatically

## Main URL

- [Gateway](http://127.0.0.1:8000)

## Demo Accounts

- `admin@checker.local` / `Admin@123`
- `teacher@checker.local` / `Teacher@123`
- `student@checker.local` / `Student@123`

## Notes

- Typed answers work immediately.
- Uploaded `.txt` and text-based `.pdf` files are processed directly.
- Handwritten OCR is adapter-ready and intentionally falls back to human review when a real OCR backend is not enabled in the environment.
- The system uses a local SQLite database and local file storage so it can run on this machine without Docker.
# AI-Answer-sheet-Checking-and-Management-System
