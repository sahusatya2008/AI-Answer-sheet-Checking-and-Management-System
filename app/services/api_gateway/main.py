from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.common.config import STATIC_DIR, TEMPLATE_DIR, UPLOAD_DIR, settings
from app.common.db import get_user_by_email, get_user_by_id, init_db, upsert_marking_scheme
from app.common.domain import Role, StrictnessLevel
from app.common.exam_workflow import evaluate_exam_attempt_by_services
from app.common.school_db import (
    add_student_to_class,
    assign_class_to_exam,
    assign_teacher_to_exam,
    create_class_room,
    create_exam_attempt,
    create_exam_question,
    create_exam_set,
    create_managed_exam,
    create_managed_user,
    get_class_management_detail,
    get_class_room,
    get_exam_attempt,
    get_exam_management_detail,
    get_exam_set,
    get_latest_exam_attempt,
    get_managed_exam,
    get_managed_user,
    get_student_profile_detail,
    get_teacher_profile_detail,
    init_school_db,
    list_activity_logs,
    list_class_rooms,
    list_classes_for_student,
    list_classes_for_teacher,
    list_exam_attempts,
    list_exam_roster,
    list_exam_sets,
    list_exam_teachers,
    list_managed_exams,
    list_managed_users,
    list_peer_attempt_texts,
    list_review_queue,
    list_student_exam_view,
    list_students,
    list_students_for_class,
    list_teacher_exam_overview,
    list_teachers,
    log_activity,
    release_exam_attempt,
    remove_student_from_class,
    save_exam_attempt_report,
    update_class_room,
    update_exam_attempt_status,
    update_managed_exam,
    update_managed_user,
)
from app.common.security import create_access_token, decode_access_token, verify_password
from app.common.service_client import service_client
from app.common.storage import storage


app = FastAPI(title="AI Answer Sheet Checker Gateway")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.on_event("startup")
def startup() -> None:
    init_db()
    init_school_db()


@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok", "service": "gateway"}


def current_user_optional(request: Request) -> Optional[Dict[str, Any]]:
    token = request.cookies.get("access_token")
    if not token:
        return None
    try:
        payload = decode_access_token(token)
        return get_user_by_id(int(payload["sub"]))
    except Exception:
        return None


def require_user(request: Request) -> Dict[str, Any]:
    user = current_user_optional(request)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    return user


def require_roles(*allowed_roles: Role):
    allowed = {role.value for role in allowed_roles}

    def dependency(request: Request) -> Dict[str, Any]:
        user = require_user(request)
        if user["role"] not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
        return user

    return dependency


def redirect_with_message(path: str, *, error: Optional[str] = None, notice: Optional[str] = None) -> RedirectResponse:
    params: Dict[str, str] = {}
    if error:
        params["error"] = error
    if notice:
        params["notice"] = notice
    target = path
    if params:
        target = f"{path}?{urlencode(params)}"
    return RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)


def nav_items(user: Dict[str, Any]) -> List[Dict[str, str]]:
    if user["role"] == Role.ADMIN.value:
        return [
            {"label": "Overview", "href": "/dashboard", "key": "dashboard"},
            {"label": "Students", "href": "/admin/students", "key": "students"},
            {"label": "Teachers", "href": "/admin/teachers", "key": "teachers"},
            {"label": "Classes", "href": "/admin/classes", "key": "classes"},
            {"label": "Exams", "href": "/admin/exams", "key": "exams"},
            {"label": "Logs", "href": "/admin/logs", "key": "logs"},
        ]
    if user["role"] == Role.TEACHER.value:
        return [
            {"label": "Overview", "href": "/dashboard", "key": "dashboard"},
            {"label": "Assigned Exams", "href": "/teacher/exams", "key": "teacher_exams"},
        ]
    return [
        {"label": "Overview", "href": "/dashboard", "key": "dashboard"},
        {"label": "My Exams", "href": "/student/exams", "key": "student_exams"},
    ]


def render_page(
    request: Request,
    template_name: str,
    *,
    context: Optional[Dict[str, Any]] = None,
    active_page: str = "dashboard",
    title: str = "AI Answer Sheet Checker",
):
    payload: Dict[str, Any] = context.copy() if context else {}
    payload["request"] = request
    payload["title"] = title
    payload["error"] = request.query_params.get("error")
    payload["notice"] = request.query_params.get("notice")
    user = payload.get("user") or current_user_optional(request)
    payload["user"] = user
    payload["nav_items"] = nav_items(user) if user else []
    payload["active_page"] = active_page
    return templates.TemplateResponse(template_name, payload)


async def get_service_health() -> List[Dict[str, Any]]:
    services: List[Dict[str, Any]] = []
    async with service_client() as client:
        for name, url in settings.service_urls.items():
            if name == "gateway":
                services.append({"service": "gateway", "healthy": True, "details": {"status": "ok"}})
                continue
            try:
                response = await client.get(f"{url}/health")
                services.append({"service": name, "healthy": response.status_code == 200, "details": response.json()})
            except Exception as exc:
                services.append({"service": name, "healthy": False, "details": {"error": str(exc)}})
    return services


def _require_valid_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not EMAIL_PATTERN.match(cleaned):
        raise HTTPException(status_code=422, detail="Please provide a valid email address.")
    return cleaned


def _role_home(user: Dict[str, Any]) -> str:
    return "/dashboard"


def _user_can_access_exam(user: Dict[str, Any], exam_id: int) -> bool:
    if user["role"] == Role.ADMIN.value:
        return True
    if user["role"] == Role.TEACHER.value:
        return any(item["id"] == exam_id for item in list_teacher_exam_overview(user["id"]))
    if user["role"] == Role.STUDENT.value:
        return any(item["exam_id"] == exam_id for item in list_student_exam_view(user["id"]))
    return False


def _require_exam_access(user: Dict[str, Any], exam_id: int) -> None:
    if not _user_can_access_exam(user, exam_id):
        raise HTTPException(status_code=403, detail="You cannot access this exam.")


def _require_attempt_access(user: Dict[str, Any], attempt: Dict[str, Any]) -> None:
    if user["role"] == Role.ADMIN.value:
        return
    if user["role"] == Role.TEACHER.value and _user_can_access_exam(user, int(attempt["exam_id"])):
        return
    if user["role"] == Role.STUDENT.value and int(attempt["student_id"]) == int(user["id"]):
        return
    raise HTTPException(status_code=403, detail="You cannot access this answer sheet.")


def _safe_upload_path(raw_path: str) -> Path:
    path = Path(raw_path).resolve()
    upload_root = UPLOAD_DIR.resolve()
    if upload_root not in path.parents and path != upload_root:
        raise HTTPException(status_code=403, detail="File access denied.")
    if not path.exists():
        raise HTTPException(status_code=404, detail="File not found.")
    return path


async def _save_uploaded_file(prefix: str, file: UploadFile) -> str:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=422, detail="Uploaded file is empty.")
    safe_name = f"{prefix}_{file.filename or 'upload.bin'}"
    return storage.save_upload(safe_name, content)


def _default_scheme_payload(question: Dict[str, Any], strictness: str) -> Dict[str, Any]:
    max_marks = float(question["max_marks"])
    return {
        "question_id": int(question["id"]),
        "strictness": strictness,
        "partial_marking": True,
        "max_marks": max_marks,
        "steps": [
            {"name": "core_answer", "marks": round(max_marks * 0.4, 2), "description": "Core correctness of the answer."},
            {"name": "coverage", "marks": round(max_marks * 0.3, 2), "description": "Coverage of expected concepts or steps."},
            {"name": "clarity", "marks": round(max_marks * 0.15, 2), "description": "Clarity and readability."},
            {"name": "logic", "marks": round(max_marks * 0.15, 2), "description": "Logical structure and reasoning."},
        ],
        "rubric_weights": {
            "correctness": 0.4,
            "completeness": 0.3,
            "clarity": 0.15,
            "logical_structure": 0.15,
        },
    }


@app.get("/")
async def home(request: Request):
    user = current_user_optional(request)
    if user:
        return RedirectResponse(_role_home(user), status_code=status.HTTP_302_FOUND)
    return render_page(
        request,
        "index.html",
        context={
            "demo_accounts": [
                {"role": "Admin", "email": "admin@checker.local", "password": "Admin@123"},
                {"role": "Teacher", "email": "teacher@checker.local", "password": "Teacher@123"},
                {"role": "Student", "email": "student@checker.local", "password": "Student@123"},
            ]
        },
        active_page="login",
        title="Login",
    )


@app.post("/register")
async def register_disabled():
    return redirect_with_message("/", error="Public registration is disabled. Only the admin can create student and teacher accounts.")


@app.post("/login")
async def login(email: str = Form(...), password: str = Form(...)):
    user = get_user_by_email(email.strip().lower())
    if not user or not verify_password(password, user["password_hash"]):
        return redirect_with_message("/", error="Invalid email or password.")
    token = create_access_token(str(user["id"]), user["role"])
    response = RedirectResponse("/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    response.set_cookie("access_token", token, httponly=True, samesite="lax", max_age=60 * 60 * 12)
    return response


@app.get("/logout")
async def logout():
    response = redirect_with_message("/", notice="You have been logged out.")
    response.delete_cookie("access_token")
    return response


@app.get("/dashboard")
async def dashboard(request: Request, user: Dict[str, Any] = Depends(require_user)):
    if user["role"] == Role.ADMIN.value:
        exams = list_managed_exams()
        context = {
            "summary_cards": [
                {"label": "Students", "value": len(list_students()), "href": "/admin/students"},
                {"label": "Teachers", "value": len(list_teachers()), "href": "/admin/teachers"},
                {"label": "Classes", "value": len(list_class_rooms()), "href": "/admin/classes"},
                {"label": "Exams", "value": len(exams), "href": "/admin/exams"},
                {"label": "Review Queue", "value": len(list_review_queue()), "href": "/admin/exams"},
            ],
            "services": await get_service_health(),
            "recent_logs": list_activity_logs(8),
        }
    elif user["role"] == Role.TEACHER.value:
        exams = list_teacher_exam_overview(user["id"])
        attempts = list_exam_attempts(teacher_id=user["id"])
        context = {
            "summary_cards": [
                {"label": "Assigned Exams", "value": len(exams), "href": "/teacher/exams"},
                {"label": "Linked Classes", "value": len(list_classes_for_teacher(user["id"])), "href": "/teacher/exams"},
                {"label": "Uploaded Sheets", "value": len(attempts), "href": "/teacher/exams"},
                {"label": "Needs Review", "value": len([item for item in attempts if item["needs_human_review"]]), "href": "/teacher/exams"},
            ],
            "assigned_exams": exams[:6],
        }
    else:
        exams = list_student_exam_view(user["id"])
        context = {
            "summary_cards": [
                {"label": "Assigned Exams", "value": len(exams), "href": "/student/exams"},
                {"label": "Attempted", "value": len([item for item in exams if item["attempt"]]), "href": "/student/exams"},
                {"label": "Released", "value": len([item for item in exams if item["attempt"] and item["attempt"]["status"] == "released"]), "href": "/student/exams"},
                {"label": "Classes", "value": len(list_classes_for_student(user["id"])), "href": "/student/exams"},
            ],
            "student_exams": exams[:6],
        }
    return render_page(request, "dashboard.html", context={"user": user, **context}, title="Overview")


@app.get("/admin/students")
async def admin_students(request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    return render_page(
        request,
        "admin_users.html",
        context={"user": user, "users_list": list_students(), "role_type": "student"},
        active_page="students",
        title="Student Management",
    )


@app.post("/admin/students/create")
async def admin_students_create(
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    roll_number: str = Form(""),
    phone: str = Form(""),
    profile_notes: str = Form(""),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    try:
        created = create_managed_user(
            name=name.strip(),
            email=_require_valid_email(email),
            password=password,
            role=Role.STUDENT.value,
            roll_number=roll_number.strip(),
            phone=phone.strip(),
            profile_notes=profile_notes.strip(),
            created_by=user["id"],
        )
    except ValueError as exc:
        return redirect_with_message("/admin/students", error=str(exc))
    log_activity(user["id"], "create_student", "user", created["id"], {"email": created["email"]})
    return redirect_with_message("/admin/students", notice="Student created.")


@app.get("/admin/students/{student_id}")
async def admin_student_detail(student_id: int, request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    profile = get_student_profile_detail(student_id)
    if not profile["user"] or profile["user"]["role"] != Role.STUDENT.value:
        raise HTTPException(status_code=404, detail="Student not found.")
    classes = list_class_rooms()
    enrolled_ids = {item["id"] for item in profile["classes"]}
    available_classes = [item for item in classes if item["id"] not in enrolled_ids]
    return render_page(
        request,
        "admin_user_detail.html",
        context={
            "user": user,
            "profile": profile,
            "role_type": "student",
            "available_classes": available_classes,
        },
        active_page="students",
        title="Student Profile",
    )


@app.post("/admin/students/{student_id}/update")
async def admin_student_update(
    student_id: int,
    name: str = Form(...),
    email: str = Form(...),
    roll_number: str = Form(""),
    phone: str = Form(""),
    status_value: str = Form("active"),
    profile_notes: str = Form(""),
    password: str = Form(""),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    update_managed_user(
        student_id,
        name=name.strip(),
        email=_require_valid_email(email),
        roll_number=roll_number.strip(),
        phone=phone.strip(),
        status=status_value.strip(),
        profile_notes=profile_notes.strip(),
        password=password.strip(),
    )
    log_activity(user["id"], "update_student", "user", student_id, {"email": email.strip().lower()})
    return redirect_with_message(f"/admin/students/{student_id}", notice="Student updated.")


@app.get("/admin/teachers")
async def admin_teachers(request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    return render_page(
        request,
        "admin_users.html",
        context={"user": user, "users_list": list_teachers(), "role_type": "teacher"},
        active_page="teachers",
        title="Teacher Management",
    )


@app.post("/admin/teachers/create")
async def admin_teachers_create(
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    subject: str = Form(...),
    phone: str = Form(""),
    profile_notes: str = Form(""),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    try:
        created = create_managed_user(
            name=name.strip(),
            email=_require_valid_email(email),
            password=password,
            role=Role.TEACHER.value,
            subject=subject.strip(),
            phone=phone.strip(),
            profile_notes=profile_notes.strip(),
            created_by=user["id"],
        )
    except ValueError as exc:
        return redirect_with_message("/admin/teachers", error=str(exc))
    log_activity(user["id"], "create_teacher", "user", created["id"], {"email": created["email"], "subject": subject.strip()})
    return redirect_with_message("/admin/teachers", notice="Teacher created.")


@app.get("/admin/teachers/{teacher_id}")
async def admin_teacher_detail(teacher_id: int, request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    profile = get_teacher_profile_detail(teacher_id)
    if not profile["user"] or profile["user"]["role"] != Role.TEACHER.value:
        raise HTTPException(status_code=404, detail="Teacher not found.")
    return render_page(
        request,
        "admin_user_detail.html",
        context={"user": user, "profile": profile, "role_type": "teacher", "available_classes": []},
        active_page="teachers",
        title="Teacher Profile",
    )


@app.post("/admin/teachers/{teacher_id}/update")
async def admin_teacher_update(
    teacher_id: int,
    name: str = Form(...),
    email: str = Form(...),
    subject: str = Form(""),
    phone: str = Form(""),
    status_value: str = Form("active"),
    profile_notes: str = Form(""),
    password: str = Form(""),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    update_managed_user(
        teacher_id,
        name=name.strip(),
        email=_require_valid_email(email),
        subject=subject.strip(),
        phone=phone.strip(),
        status=status_value.strip(),
        profile_notes=profile_notes.strip(),
        password=password.strip(),
    )
    log_activity(user["id"], "update_teacher", "user", teacher_id, {"email": email.strip().lower(), "subject": subject.strip()})
    return redirect_with_message(f"/admin/teachers/{teacher_id}", notice="Teacher updated.")


@app.get("/admin/classes")
async def admin_classes(request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    return render_page(
        request,
        "admin_classes.html",
        context={"user": user, "classes_list": list_class_rooms(), "teachers": list_teachers()},
        active_page="classes",
        title="Class Management",
    )


@app.post("/admin/classes/create")
async def admin_classes_create(
    name: str = Form(...),
    section: str = Form(""),
    description: str = Form(""),
    homeroom_teacher_id: Optional[int] = Form(None),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    classroom = create_class_room(name.strip(), section.strip(), description.strip(), homeroom_teacher_id)
    log_activity(user["id"], "create_class", "class", classroom["id"], {"name": name.strip(), "section": section.strip()})
    return redirect_with_message("/admin/classes", notice="Class created.")


@app.get("/admin/classes/{class_id}")
async def admin_class_detail(class_id: int, request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    detail = get_class_management_detail(class_id)
    if not detail["classroom"]:
        raise HTTPException(status_code=404, detail="Class not found.")
    enrolled = {item["id"] for item in detail["students"]}
    available_students = [item for item in list_students() if item["id"] not in enrolled and item["status"] == "active"]
    return render_page(
        request,
        "admin_class_detail.html",
        context={
            "user": user,
            "detail": detail,
            "teachers": list_teachers(),
            "available_students": available_students,
        },
        active_page="classes",
        title="Class Detail",
    )


@app.post("/admin/classes/{class_id}/update")
async def admin_class_update(
    class_id: int,
    name: str = Form(...),
    section: str = Form(""),
    description: str = Form(""),
    homeroom_teacher_id: Optional[int] = Form(None),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    update_class_room(class_id, name.strip(), section.strip(), description.strip(), homeroom_teacher_id)
    log_activity(user["id"], "update_class", "class", class_id, {"name": name.strip(), "section": section.strip()})
    return redirect_with_message(f"/admin/classes/{class_id}", notice="Class updated.")


@app.post("/admin/classes/{class_id}/students/add")
async def admin_class_add_student(
    class_id: int,
    student_id: int = Form(...),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    add_student_to_class(class_id, student_id)
    log_activity(user["id"], "add_student_to_class", "class", class_id, {"student_id": student_id})
    return redirect_with_message(f"/admin/classes/{class_id}", notice="Student added to class.")


@app.post("/admin/classes/{class_id}/students/{student_id}/remove")
async def admin_class_remove_student(class_id: int, student_id: int, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    remove_student_from_class(class_id, student_id)
    log_activity(user["id"], "remove_student_from_class", "class", class_id, {"student_id": student_id})
    return redirect_with_message(f"/admin/classes/{class_id}", notice="Student removed from class.")


@app.get("/admin/exams")
async def admin_exams(request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    return render_page(
        request,
        "admin_exams.html",
        context={"user": user, "exams_list": list_managed_exams(), "teachers": list_teachers()},
        active_page="exams",
        title="Exam Management",
    )


@app.post("/admin/exams/create")
async def admin_exams_create(
    title: str = Form(...),
    subject: str = Form(...),
    strictness: str = Form(StrictnessLevel.BALANCED.value),
    primary_teacher_id: int = Form(...),
    description: str = Form(""),
    rules_text: str = Form(""),
    status_value: str = Form("draft"),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    exam = create_managed_exam(
        title=title.strip(),
        subject=subject.strip(),
        strictness=strictness,
        primary_teacher_id=primary_teacher_id,
        description=description.strip(),
        rules_text=rules_text.strip(),
        status=status_value.strip(),
        created_by=user["id"],
    )
    log_activity(user["id"], "create_exam", "exam", exam["id"], {"title": exam["title"], "subject": exam["subject"]})
    return redirect_with_message(f"/admin/exams/{exam['id']}", notice="Exam created.")


@app.get("/admin/exams/{exam_id}")
async def admin_exam_detail(exam_id: int, request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    detail = get_exam_management_detail(exam_id)
    if not detail["exam"]:
        raise HTTPException(status_code=404, detail="Exam not found.")
    assigned_teacher_ids = {item["id"] for item in detail["teachers"]}
    assigned_class_ids = {item["id"] for item in detail["classes"]}
    available_teachers = [item for item in list_teachers() if item["id"] not in assigned_teacher_ids]
    available_classes = [item for item in list_class_rooms() if item["id"] not in assigned_class_ids]
    selected_students: List[Dict[str, Any]] = []
    seen_students = set()
    for classroom in detail["classes"]:
        for student in list_students_for_class(classroom["id"]):
            if student["id"] in seen_students:
                continue
            seen_students.add(student["id"])
            tagged = dict(student)
            tagged["class_label"] = f"{classroom['name']} {classroom['section']}".strip()
            selected_students.append(tagged)
    return render_page(
        request,
        "admin_exam_detail.html",
        context={
            "user": user,
            "detail": detail,
            "teachers": list_teachers(),
            "available_teachers": available_teachers,
            "available_classes": available_classes,
            "selected_students": selected_students,
        },
        active_page="exams",
        title="Exam Detail",
    )


@app.post("/admin/exams/{exam_id}/update")
async def admin_exam_update(
    exam_id: int,
    title: str = Form(...),
    subject: str = Form(...),
    strictness: str = Form(...),
    primary_teacher_id: int = Form(...),
    description: str = Form(""),
    rules_text: str = Form(""),
    status_value: str = Form("draft"),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    update_managed_exam(
        exam_id,
        title=title.strip(),
        subject=subject.strip(),
        strictness=strictness,
        primary_teacher_id=primary_teacher_id,
        description=description.strip(),
        rules_text=rules_text.strip(),
        status=status_value.strip(),
    )
    log_activity(user["id"], "update_exam", "exam", exam_id, {"title": title.strip(), "subject": subject.strip()})
    return redirect_with_message(f"/admin/exams/{exam_id}", notice="Exam updated.")


@app.post("/admin/exams/{exam_id}/teachers/add")
async def admin_exam_add_teacher(
    exam_id: int,
    teacher_id: int = Form(...),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    assign_teacher_to_exam(exam_id, teacher_id)
    log_activity(user["id"], "assign_teacher_to_exam", "exam", exam_id, {"teacher_id": teacher_id})
    return redirect_with_message(f"/admin/exams/{exam_id}", notice="Teacher assigned to exam.")


@app.post("/admin/exams/{exam_id}/classes/add")
async def admin_exam_add_class(
    exam_id: int,
    class_id: int = Form(...),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    assign_class_to_exam(exam_id, class_id)
    log_activity(user["id"], "assign_class_to_exam", "exam", exam_id, {"class_id": class_id})
    return redirect_with_message(f"/admin/exams/{exam_id}", notice="Class assigned to exam.")


@app.post("/admin/exams/{exam_id}/sets/add")
async def admin_exam_add_set(
    exam_id: int,
    set_code: str = Form(...),
    question_paper: UploadFile = File(...),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    path = await _save_uploaded_file(f"question_paper_exam_{exam_id}_{set_code.upper()}", question_paper)
    exam_set = create_exam_set(exam_id, set_code.strip().upper(), path, question_paper.filename or "question-paper.pdf")
    log_activity(user["id"], "upload_question_paper", "exam_set", exam_set["id"], {"exam_id": exam_id, "set_code": set_code.strip().upper()})
    return redirect_with_message(f"/admin/exams/{exam_id}", notice="Question paper set uploaded.")


@app.post("/admin/exams/{exam_id}/questions/add")
async def admin_exam_add_question(
    exam_id: int,
    question_number: str = Form(...),
    prompt: str = Form(...),
    model_answer: str = Form(...),
    answer_type: str = Form("subjective"),
    max_marks: float = Form(...),
    checking_notes: str = Form(""),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    question = create_exam_question(
        exam_id=exam_id,
        question_number=question_number.strip(),
        prompt=prompt.strip(),
        model_answer=model_answer.strip(),
        answer_type=answer_type.strip(),
        max_marks=max_marks,
        checking_notes=checking_notes.strip(),
    )
    exam = get_managed_exam(exam_id) or {"strictness": StrictnessLevel.BALANCED.value}
    upsert_marking_scheme(question["id"], _default_scheme_payload(question, exam["strictness"]))
    log_activity(user["id"], "create_question", "question", question["id"], {"exam_id": exam_id, "question_number": question_number.strip()})
    return redirect_with_message(f"/admin/exams/{exam_id}", notice="Question and marking scheme added.")


@app.post("/admin/exams/{exam_id}/attempts/upload")
async def admin_exam_upload_attempt(
    exam_id: int,
    class_id: int = Form(...),
    student_id: int = Form(...),
    set_id: int = Form(...),
    answer_text_hint: str = Form(""),
    answer_sheet: UploadFile = File(...),
    user: Dict[str, Any] = Depends(require_roles(Role.ADMIN)),
):
    valid_students = {item["id"] for item in list_students_for_class(class_id)}
    if student_id not in valid_students:
        return redirect_with_message(f"/admin/exams/{exam_id}", error="Selected student is not enrolled in the selected class.")
    path = await _save_uploaded_file(f"answer_sheet_exam_{exam_id}_student_{student_id}", answer_sheet)
    attempt = create_exam_attempt(
        exam_id=exam_id,
        class_id=class_id,
        student_id=student_id,
        set_id=set_id,
        uploaded_by_admin_id=user["id"],
        answer_sheet_path=path,
        answer_sheet_name=answer_sheet.filename or "answer-sheet.pdf",
        answer_text_hint=answer_text_hint.strip(),
    )
    log_activity(user["id"], "upload_answer_sheet", "exam_attempt", attempt["id"], {"exam_id": exam_id, "student_id": student_id, "class_id": class_id, "set_id": set_id})
    return redirect_with_message(f"/admin/exams/{exam_id}", notice="Answer sheet uploaded and ready for teacher evaluation.")


@app.get("/teacher/exams")
async def teacher_exams(request: Request, user: Dict[str, Any] = Depends(require_roles(Role.TEACHER, Role.ADMIN))):
    exams = list_teacher_exam_overview(user["id"]) if user["role"] == Role.TEACHER.value else list_managed_exams()
    return render_page(
        request,
        "teacher_exams.html",
        context={"user": user, "exams_list": exams},
        active_page="teacher_exams" if user["role"] == Role.TEACHER.value else "exams",
        title="Assigned Exams" if user["role"] == Role.TEACHER.value else "Exam Operations",
    )


@app.get("/teacher/exams/{exam_id}")
async def teacher_exam_detail(exam_id: int, request: Request, user: Dict[str, Any] = Depends(require_roles(Role.TEACHER, Role.ADMIN))):
    _require_exam_access(user, exam_id)
    detail = get_exam_management_detail(exam_id)
    return render_page(
        request,
        "teacher_exam_detail.html",
        context={"user": user, "detail": detail},
        active_page="teacher_exams" if user["role"] == Role.TEACHER.value else "exams",
        title="Teacher Exam Workspace",
    )


@app.get("/student/exams")
async def student_exams(request: Request, user: Dict[str, Any] = Depends(require_roles(Role.STUDENT))):
    exams = list_student_exam_view(user["id"])
    attempted = [item for item in exams if item["attempt"]]
    not_attempted = [item for item in exams if not item["attempt"]]
    return render_page(
        request,
        "student_exams.html",
        context={"user": user, "attempted_exams": attempted, "not_attempted_exams": not_attempted},
        active_page="student_exams",
        title="My Exams",
    )


@app.get("/student/exams/{exam_id}")
async def student_exam_detail(exam_id: int, request: Request, user: Dict[str, Any] = Depends(require_roles(Role.STUDENT))):
    _require_exam_access(user, exam_id)
    exam = get_managed_exam(exam_id)
    attempt = get_latest_exam_attempt(exam_id, user["id"])
    return render_page(
        request,
        "student_exam_detail.html",
        context={"user": user, "exam": exam, "attempt": attempt, "exam_sets": list_exam_sets(exam_id)},
        active_page="student_exams",
        title="Exam Detail",
    )


@app.get("/attempts/{attempt_id}")
async def attempt_detail(attempt_id: int, request: Request, user: Dict[str, Any] = Depends(require_user)):
    attempt = get_exam_attempt(attempt_id)
    if not attempt:
        raise HTTPException(status_code=404, detail="Answer sheet not found.")
    _require_attempt_access(user, attempt)
    questions = get_exam_management_detail(int(attempt["exam_id"]))["questions"]
    show_report = user["role"] in {Role.ADMIN.value, Role.TEACHER.value} or attempt["status"] == "released"
    return render_page(
        request,
        "attempt_detail.html",
        context={"user": user, "attempt": attempt, "questions": questions, "show_report": show_report},
        active_page="teacher_exams" if user["role"] == Role.TEACHER.value else ("student_exams" if user["role"] == Role.STUDENT.value else "exams"),
        title="Answer Sheet Workspace",
    )


@app.post("/attempts/{attempt_id}/evaluate")
async def evaluate_attempt(
    attempt_id: int,
    action: str = Form("save"),
    user: Dict[str, Any] = Depends(require_roles(Role.TEACHER, Role.ADMIN)),
):
    attempt = get_exam_attempt(attempt_id)
    if not attempt:
        raise HTTPException(status_code=404, detail="Answer sheet not found.")
    _require_attempt_access(user, attempt)
    exam = get_managed_exam(int(attempt["exam_id"]))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found.")
    exam_set = get_exam_set(int(attempt["set_id"])) if attempt.get("set_id") else None
    questions = get_exam_management_detail(int(attempt["exam_id"]))["questions"]
    peer_texts = list_peer_attempt_texts(int(attempt["exam_id"]), attempt_id)

    try:
        update_exam_attempt_status(attempt_id, "evaluating")
        report = await evaluate_exam_attempt_by_services(
            attempt=attempt,
            exam=exam,
            exam_set=exam_set,
            questions=questions,
            peer_texts=peer_texts,
        )
        save_exam_attempt_report(
            attempt_id=attempt_id,
            extracted_text=report["extracted_text"],
            report_json=report,
            evaluated_by_teacher_id=user["id"],
            release=action == "release",
        )
        log_activity(
            user["id"],
            "release_evaluation" if action == "release" else "save_evaluation",
            "exam_attempt",
            attempt_id,
            {"exam_id": attempt["exam_id"], "student_id": attempt["student_id"], "action": action},
        )
        return redirect_with_message(f"/attempts/{attempt_id}", notice="Evaluation completed and released." if action == "release" else "Evaluation saved.")
    except Exception as exc:
        update_exam_attempt_status(attempt_id, "evaluation_failed")
        return redirect_with_message(f"/attempts/{attempt_id}", error=f"Evaluation failed: {str(exc)}")


@app.post("/attempts/{attempt_id}/release")
async def release_attempt_only(attempt_id: int, user: Dict[str, Any] = Depends(require_roles(Role.TEACHER, Role.ADMIN))):
    attempt = get_exam_attempt(attempt_id)
    if not attempt:
        raise HTTPException(status_code=404, detail="Answer sheet not found.")
    _require_attempt_access(user, attempt)
    release_exam_attempt(attempt_id, user["id"])
    log_activity(user["id"], "release_marks", "exam_attempt", attempt_id, {"exam_id": attempt["exam_id"], "student_id": attempt["student_id"]})
    return redirect_with_message(f"/attempts/{attempt_id}", notice="Marks released to the student.")


@app.get("/admin/logs")
async def admin_logs(request: Request, user: Dict[str, Any] = Depends(require_roles(Role.ADMIN))):
    return render_page(
        request,
        "admin_logs.html",
        context={"user": user, "logs": list_activity_logs(250)},
        active_page="logs",
        title="Activity Logs",
    )


@app.get("/files/attempts/{attempt_id}/answer-sheet")
async def answer_sheet_file(attempt_id: int, user: Dict[str, Any] = Depends(require_user)):
    attempt = get_exam_attempt(attempt_id)
    if not attempt:
        raise HTTPException(status_code=404, detail="Answer sheet not found.")
    _require_attempt_access(user, attempt)
    return FileResponse(_safe_upload_path(attempt["answer_sheet_path"]))


@app.get("/files/exam-sets/{set_id}/question-paper")
async def question_paper_file(set_id: int, user: Dict[str, Any] = Depends(require_user)):
    exam_set = get_exam_set(set_id)
    if not exam_set:
        raise HTTPException(status_code=404, detail="Question paper not found.")
    _require_exam_access(user, int(exam_set["exam_id"]))
    if not exam_set["question_paper_path"]:
        raise HTTPException(status_code=404, detail="Question paper file not uploaded.")
    return FileResponse(_safe_upload_path(exam_set["question_paper_path"]))


@app.get("/api/exams/{exam_id}")
async def api_exam_detail(exam_id: int, user: Dict[str, Any] = Depends(require_user)):
    _require_exam_access(user, exam_id)
    return JSONResponse(get_exam_management_detail(exam_id))


@app.get("/api/attempts/{attempt_id}")
async def api_attempt_detail(attempt_id: int, user: Dict[str, Any] = Depends(require_user)):
    attempt = get_exam_attempt(attempt_id)
    if not attempt:
        raise HTTPException(status_code=404, detail="Answer sheet not found.")
    _require_attempt_access(user, attempt)
    return JSONResponse(attempt)
