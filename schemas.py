from pydantic import BaseModel, EmailStr
from typing import Literal, List, Optional


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str


class RegisterResponse(BaseModel):
    id: int
    email: str
    message: str = "User registered successfully"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds


class Citation(BaseModel):
    doc_id: Optional[int] = None
    page: Optional[int] = None
    source: Optional[str] = None
    snippet: str


class QARequest(BaseModel):
    question: str
    top_k: int = 5
    mode: Literal["extractive", "rag"] = "extractive"


class QAResponse(BaseModel):
    mode: Literal["extractive", "rag"]
    answer: str
    citations: List[Citation]


class CompareByKeywordRequest(BaseModel):
    doc_id1: int
    doc_id2: int
    keyword: str


class ComparisonResult(BaseModel):
    doc_id: int
    filename: str
    found: bool
    extracted_content: Optional[str] = None


class CompareByKeywordResponse(BaseModel):
    keyword: str
    doc1_result: ComparisonResult
    doc2_result: ComparisonResult
    difference_analysis: str  # LLMが自由に記述した詳細な修正提案
    has_difference: bool


class UploadDocResponse(BaseModel):
    doc_id: int  # アップロードしたドキュメントのID（比較時に使用）
    filename: str
    visibility: str  # "public" or "private"
    classification: str
    chunks: int  # 生成されたチャンク数
    message: str = "Document uploaded successfully"
