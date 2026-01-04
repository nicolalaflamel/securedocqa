from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, Depends, HTTPException, status, File, UploadFile, Form
import tempfile
from sqlalchemy.orm import Session
import re

from db import engine, get_db
from models import User, SessionToken, Document, DocumentChunk
from schemas import LoginRequest, LoginResponse, RegisterRequest, RegisterResponse
from auth_utils import verify_password, generate_token, hash_password
import os
from config import CHROMA_DIR, ANTHROPIC_API_KEY, ANTHROPIC_MODEL
from langchain_chroma import Chroma
from langchain_anthropic import ChatAnthropic
from langchain_community.embeddings import SentenceTransformerEmbeddings
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_core.documents import Document as LangChainDocument
from langchain_text_splitters import RecursiveCharacterTextSplitter
import uuid
from schemas import (
    QARequest,
    QAResponse,
    Citation,
    CompareByKeywordRequest,
    CompareByKeywordResponse,
    ComparisonResult,
    UploadDocResponse,
)
from auth_deps import get_current_user

app = FastAPI()
SESSION_TTL_MINUTES = 60

CHUNK_SIZE = 800
CHUNK_OVERLAP = 120

embeddings = SentenceTransformerEmbeddings(
    model_name="sentence-transformers/all-MiniLM-L6-v2"
)

vectordb = Chroma(
    persist_directory=CHROMA_DIR,
    embedding_function=embeddings,
    collection_name="securedocqa",
)

llm = ChatAnthropic(
    model=ANTHROPIC_MODEL,
    temperature=0,
    api_key=ANTHROPIC_API_KEY,
)


def split_markdown_by_headers(text: str, filename: str) -> list[LangChainDocument]:
    """
    Markdown テキストを見出し単位で分割。
    見出しがない場合は RecursiveCharacterTextSplitter で分割。
    """
    # 見出しのパターン（# から ###### まで）
    header_pattern = r"^(#{1,6})\s+(.+)$"
    lines = text.split("\n")

    # 見出しが存在するかチェック
    has_headers = any(re.match(header_pattern, line) for line in lines)

    if not has_headers:
        # 見出しがない場合は RecursiveCharacterTextSplitter を使用
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
        )
        doc = LangChainDocument(
            page_content=text,
            metadata={"source": filename, "page": 0},
        )
        return splitter.split_documents([doc])

    # 見出し単位で分割
    chunks = []
    current_chunk = []
    current_header = None

    for line in lines:
        header_match = re.match(header_pattern, line)
        if header_match:
            # 新しい見出しを発見
            if current_chunk:
                # 前のチャンクを保存
                chunk_text = "\n".join(current_chunk).strip()
                if chunk_text:
                    chunks.append(
                        LangChainDocument(
                            page_content=chunk_text,
                            metadata={
                                "source": filename,
                                "page": 0,
                                "header": current_header,
                            },
                        )
                    )
            current_header = header_match.group(2)
            current_chunk = [line]
        else:
            current_chunk.append(line)

    # 最後のチャンクを保存
    if current_chunk:
        chunk_text = "\n".join(current_chunk).strip()
        if chunk_text:
            chunks.append(
                LangChainDocument(
                    page_content=chunk_text,
                    metadata={
                        "source": filename,
                        "page": 0,
                        "header": current_header,
                    },
                )
            )

    return chunks


def build_acl_filter(user: User):
    """
    ユーザーのロールに基づいてACLフィルタを構築。
    - admin ロール: すべてのドキュメントにアクセス可能
    - general ロール: public ドキュメント + 自分のドキュメント (user:{user_id})
    """
    if user.role == "admin":
        return None  # フィルタなし
    else:
        # general ロール: public または user:{user_id}
        return [("public", "user:" + str(user.id))]


def search_documents(query: str, acl_filter, top_k: int = 5):
    """
    ベクトル検索でドキュメントを検索し、ACLフィルタを適用。
    Returns: (docs, citations)
    """
    # Chroma でベクトル検索
    search_results = vectordb.similarity_search_with_score(query, k=top_k * 2)

    docs = []
    citations = []

    for doc, score in search_results:
        # ACLフィルタの適用
        if acl_filter is not None:
            classification = doc.metadata.get("classification", "public")
            allowed = False
            for allowed_val in acl_filter:
                if isinstance(allowed_val, str):
                    if classification == allowed_val:
                        allowed = True
                        break
                elif isinstance(allowed_val, tuple):
                    if classification in allowed_val:
                        allowed = True
                        break
            if not allowed:
                continue

        docs.append(doc)

        # Citation を構築
        citation = Citation(
            doc_id=doc.metadata.get("doc_id"),
            page=doc.metadata.get("page"),
            source=doc.metadata.get("source"),
            snippet=doc.page_content[:200],
        )
        citations.append(citation)

        if len(docs) >= top_k:
            break

    return docs, citations


@app.get("/")
def root():
    return {"status": "ok"}


@app.post("/auth/register", response_model=RegisterResponse)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    # メールアドレスの重複チェック
    existing_user = db.query(User).filter(User.email == payload.email).one_or_none()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    # 新規ユーザー作成
    hashed_password = hash_password(payload.password)
    user = User(
        email=payload.email,
        password_hash=hashed_password,
        role="general",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return RegisterResponse(id=user.id, email=user.email)


@app.post("/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):

    user = db.query(User).filter(User.email == payload.email).one_or_none()

    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )

    # セッション発行
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=SESSION_TTL_MINUTES)
    token = generate_token()

    db.add(
        SessionToken(
            user_id=user.id,
            token=token,
            expires_at=expires_at.replace(
                tzinfo=None
            ),  # SQLite互換のためnaive化（Postgresならtz対応でもOK）
        )
    )
    db.commit()

    return LoginResponse(access_token=token, expires_in=SESSION_TTL_MINUTES * 60)


@app.post("/qa", response_model=QAResponse)
def qa(
    payload: QARequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),  # 監査ログを入れるなら使う
):
    acl_filter = build_acl_filter(user)

    # 共通検索utility関数を使用
    docs, citations = search_documents(payload.question, acl_filter, payload.top_k)

    if not docs:
        return QAResponse(
            mode=payload.mode,
            answer="該当する情報が見つかりませんでした（権限により検索対象が制限されている可能性があります）。",
            citations=[],
        )

    # ---- Extractive: LLMに渡さない----
    if payload.mode == "extractive":
        # “回答”は生成せず、根拠抜粋を返す
        answer_lines = ["（LLM生成なし）関連箇所の抜粋です："]
        for i, c in enumerate(citations, start=1):
            loc = []
            if c.source:
                loc.append(str(c.source))
            if c.page is not None:
                loc.append(f"p.{c.page}")
            header = f"[{i}] " + (" / ".join(loc) if loc else "source")
            answer_lines.append(header)
            answer_lines.append(c.snippet)
            answer_lines.append("")
        return QAResponse(
            mode="extractive",
            answer="\n".join(answer_lines).strip(),
            citations=citations,
        )

    # ---- RAG: 検索結果だけをClaudeに渡して要約・回答 ----
    # ※ 権限で絞った docs のみ渡す
    context_blocks = []
    for i, d in enumerate(docs, start=1):
        md = d.metadata or {}
        tag = f"[{i}] source={md.get('source')} page={md.get('page')} doc_id={md.get('doc_id')}"
        context_blocks.append(tag + "\n" + d.page_content)

    prompt = (
        "あなたは社内ドキュメントQAアシスタントです。\n"
        "以下のCONTEXTのみを根拠に、日本語で簡潔に回答してください。\n"
        "CONTEXTに無いことは推測せず「不明」と言ってください。\n\n"
        "CONTEXT:\n"
        + "\n\n---\n\n".join(context_blocks)
        + "\n\nQUESTION:\n"
        + payload.question
    )

    msg = llm.invoke(prompt)
    answer = msg.content if isinstance(msg.content, str) else str(msg.content)

    return QAResponse(mode="rag", answer=answer, citations=citations)


@app.get("/docs/{doc_id}/debug")
def debug_document_chunks(
    doc_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    デバッグ用: ドキュメントのチャンク内容を表示
    """
    doc = db.query(Document).filter(Document.id == doc_id).one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    # ACL チェック
    if user.role != "admin":
        if doc.classification != "public" and doc.classification != f"user:{user.id}":
            raise HTTPException(status_code=403, detail="Access denied")

    chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == doc_id).all()

    return {
        "doc_id": doc.id,
        "title": doc.title,
        "classification": doc.classification,
        "chunk_count": len(chunks),
        "chunks": [
            {
                "id": c.id,
                "chunk_id": c.chunk_id,
                "content_length": len(c.content),
                "content_preview": c.content[:200],
                "metadata": c.metadata_json,
            }
            for c in chunks[:10]  # 最初の10件のみ
        ],
    }


@app.post("/docs/compare-by-keyword", response_model=CompareByKeywordResponse)
def compare_documents_by_keyword(
    payload: CompareByKeywordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    キーワードをもとに2つのドキュメントを比較。
    両ドキュメントからキーワード関連の部分を抽出し、差分を分析。
    ユーザーは修正内容を user_notes フィールドに自由に記述可能。
    """
    # ドキュメントが存在するかチェック
    doc1 = db.query(Document).filter(Document.id == payload.doc_id1).one_or_none()
    doc2 = db.query(Document).filter(Document.id == payload.doc_id2).one_or_none()

    if not doc1 or not doc2:
        raise HTTPException(status_code=404, detail="One or both documents not found")

    # ACL チェック
    if user.role != "admin":
        if doc1.classification != "public" and doc1.classification != f"user:{user.id}":
            raise HTTPException(status_code=403, detail="Access denied to document 1")
        if doc2.classification != "public" and doc2.classification != f"user:{user.id}":
            raise HTTPException(status_code=403, detail="Access denied to document 2")

    # 各ドキュメントのチャンクを取得
    chunks1 = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == payload.doc_id1)
        .all()
    )
    chunks2 = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == payload.doc_id2)
        .all()
    )

    if not chunks1 or not chunks2:
        raise HTTPException(
            status_code=400, detail="One or both documents have no content"
        )

    # キーワード関連の内容を抽出
    keyword = payload.keyword
    extraction_prompt = f"""以下のテキストから「{keyword}」に関連する部分をすべて抽出してください。
関連する内容が見つからない場合は「見つかりませんでした」と返してください。

テキスト：
{{content}}

抽出結果："""

    # ドキュメント1の関連内容を抽出
    content1 = "\n\n".join([chunk.content for chunk in chunks1])
    # 長さ制限（最大 10000 文字）
    if len(content1) > 10000:
        content1 = content1[:10000] + "\n...(省略)"
    prompt1 = extraction_prompt.format(content=content1)

    try:
        result1 = llm.invoke(prompt1)
        extracted1 = (
            result1.content
            if isinstance(result1.content, str)
            else str(result1.content)
        )
        found1 = (
            "見つかりませんでした" not in extracted1 and len(extracted1.strip()) > 0
        )
    except Exception as e:
        extracted1 = f"エラー: {str(e)}"
        found1 = False

    # ドキュメント2の関連内容を抽出
    content2 = "\n\n".join([chunk.content for chunk in chunks2])
    # 長さ制限（最大 10000 文字）
    if len(content2) > 10000:
        content2 = content2[:10000] + "\n...(省略)"
    prompt2 = extraction_prompt.format(content=content2)

    try:
        result2 = llm.invoke(prompt2)
        extracted2 = (
            result2.content
            if isinstance(result2.content, str)
            else str(result2.content)
        )
        found2 = (
            "見つかりませんでした" not in extracted2 and len(extracted2.strip()) > 0
        )
    except Exception as e:
        extracted2 = f"エラー: {str(e)}"
        found2 = False

    # LLMで差分分析と修正提案
    has_difference = found1 != found2 or (
        found1 and found2 and extracted1 != extracted2
    )

    if has_difference:
        analysis_prompt = f"""
2つのドキュメントから「{keyword}」に関連する内容を抽出しました。

【{doc1.title}】
{extracted1}

【{doc2.title}】
{extracted2}

これら2つのドキュメントの「{keyword}」について、差分分析と修正提案をしてください。
以下の形式で、詳細で具体的な修正内容を自由に記述してください：

## 差分の要約
（両ドキュメントの違いを簡潔に説明）

## {doc2.title}への修正提案
（{doc2.title}をどのように修正すべきか、具体的な修正内容を詳しく説明）

- 修正項目1: 具体的な修正内容
- 修正項目2: 具体的な修正内容
- 修正項目3: 具体的な修正内容

## 新規追加すべき内容
（{doc1.title}にあるが{doc2.title}にない内容で、新たに追加すべき項目）

## 業務への影響と注意点
（これらの差分・修正がもたらす影響と実施時の注意点）

各項目について、詳細で実行可能な形で説明してください。
"""
        try:
            analysis_result = llm.invoke(analysis_prompt)
            analysis = (
                analysis_result.content
                if isinstance(analysis_result.content, str)
                else str(analysis_result.content)
            )
        except Exception as e:
            analysis = f"分析エラー: {str(e)}"
    else:
        if found1 and found2:
            analysis = f"「{keyword}」について、両ドキュメントで同じ内容が記述されています。特に差分はありません。"
        elif not found1 and not found2:
            analysis = f"「{keyword}」について、両ドキュメント共に記述がありません。"
        else:
            analysis = (
                f"「{keyword}」について、一方のドキュメントのみに記述があります。"
            )

    return CompareByKeywordResponse(
        keyword=keyword,
        doc1_result=ComparisonResult(
            doc_id=doc1.id,
            filename=doc1.title,
            found=found1,
            extracted_content=extracted1,
        ),
        doc2_result=ComparisonResult(
            doc_id=doc2.id,
            filename=doc2.title,
            found=found2,
            extracted_content=extracted2,
        ),
        difference_analysis=analysis,
        has_difference=has_difference,
        user_notes="",  # ユーザーが後で編集可能
    )


@app.post("/docs/upload", response_model=UploadDocResponse)
def upload_doc(
    file: UploadFile = File(...),
    visibility: str = Form("private"),  # "public" or "private"
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UploadDocResponse:
    """
    PDF または Markdown ファイルを受け取り、チャンク化して Chroma へ保存。
    監査用に document / document_chunks を DB に保存。

    レスポンスに doc_id を返すので、比較時に /docs/compare-by-keyword で使用します。
    """

    # ファイル形式チェック
    allowed_types = ("application/pdf", "text/markdown", "text/plain")
    file_extension = os.path.splitext(file.filename or "")[1].lower()

    if file.content_type not in allowed_types and file_extension not in (
        ".pdf",
        ".md",
        ".txt",
    ):
        raise HTTPException(status_code=400, detail="PDF, Markdown, or text files only")

    if visibility not in ("public", "private"):
        raise HTTPException(status_code=400, detail="visibility must be public|private")

    classification = "public" if visibility == "public" else f"user:{user.id}"

    # 1) 一時ファイルに保存
    tmp_dir = tempfile.mkdtemp()
    tmp_path = os.path.join(tmp_dir, f"{uuid.uuid4()}_{file.filename}")
    with open(tmp_path, "wb") as f:
        f.write(file.file.read())

    try:
        # 2) ファイル形式に応じてロード
        if file_extension == ".pdf":
            loader = PyPDFLoader(tmp_path)
            pages = loader.load()  # List[Document], メタデータに page 情報あり
        else:
            # Markdown または テキストファイル
            loader = TextLoader(tmp_path, encoding="utf-8")
            text = loader.load()  # List[Document]
            if not text:
                raise HTTPException(status_code=400, detail="File is empty")

            pages = [text[0]]

        # 3) DB: documents へ登録
        doc = Document(
            title=file.filename,
            source_path=file.filename,
            classification=visibility,
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)

        # 4) Split（チャンキング）
        if file_extension in (".md", ".txt"):
            # Markdown/Text: 見出し単位で分割（見出しがない場合は文字数で分割）
            chunks = split_markdown_by_headers(pages[0].page_content, file.filename)
        else:
            # PDF: RecursiveCharacterTextSplitter で分割
            splitter = RecursiveCharacterTextSplitter(
                chunk_size=CHUNK_SIZE,
                chunk_overlap=CHUNK_OVERLAP,
            )
            chunks = splitter.split_documents(pages)

        # 5) Chromaに入れる（metadataをACL対応に）
        #    chunk_id をVectorStore側IDと合わせたいなら、ここで uuid を振る
        texts = []
        metadatas = []
        ids = []

        for d in chunks:
            chunk_uuid = str(uuid.uuid4())
            ids.append(chunk_uuid)
            texts.append(d.page_content)

            md = d.metadata or {}
            metadatas.append(
                {
                    "doc_id": doc.id,
                    "source": file.filename,
                    "page": md.get("page"),
                    "classification": classification,
                    "chunk_id": chunk_uuid,
                    "visibility": visibility,
                    "owner_user_id": user.id,
                }
            )

        # embeddings を明示的に生成
        if texts:
            embedded = embeddings.embed_documents(texts)
            vectordb.add_texts(
                texts=texts, metadatas=metadatas, ids=ids, embeddings=embedded
            )

        # 6) DB: document_chunks にも保存（監査・復元用）
        #    テーブルを作った前提（DocumentChunkなど）
        for md, content in zip(metadatas, texts):
            db.add(
                DocumentChunk(
                    document_id=doc.id,
                    chunk_id=md["chunk_id"],
                    page=md.get("page"),
                    content=content,
                    metadata_json={
                        "source": md["source"],
                        "visibility": md["visibility"],
                        "owner_user_id": md["owner_user_id"],
                        "classification": md["classification"],
                    },
                )
            )
        db.commit()

        return UploadDocResponse(
            doc_id=doc.id,
            filename=file.filename,
            visibility=visibility,
            classification=classification,
            chunks=len(texts),
            message=f"Document uploaded successfully. Use doc_id={doc.id} for comparison.",
        )

    finally:
        # 一時ファイル掃除
        try:
            file.file.close()
        except Exception:
            pass
        try:
            os.remove(tmp_path)
            os.rmdir(tmp_dir)
        except Exception:
            pass


def build_acl_filter(user: User) -> dict | None:
    """
    Chromaのmetadata filter を返す
    admin: 制限なし(None)
    general: public OR (owner_user_id==自分)
    """
    if user.role == "admin":
        return None

    # general: visibility=public または owner_user_id が自分
    return {
        "$or": [
            {"visibility": "public"},
            {"owner_user_id": user.id},
        ]
    }


def docs_to_citations(docs) -> list[Citation]:
    cits: list[Citation] = []
    for d in docs:
        md = d.metadata or {}
        cits.append(
            Citation(
                doc_id=md.get("doc_id"),
                page=md.get("page"),
                source=md.get("source"),
                snippet=(
                    d.page_content[:500] + ("..." if len(d.page_content) > 500 else "")
                ),
            )
        )
    return cits
