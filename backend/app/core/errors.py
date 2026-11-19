"""统一的校验错误响应。

为什么要覆盖 FastAPI 默认的 422 处理器:
    默认处理器把 exc.errors() 原样 jsonable_encoder 后交给 JSONResponse,而每条错误都带
    `input`(请求里的原始值)。当原始值含孤立代理字符(JSON 转义 \\ud800)时,JSONResponse
    以 ensure_ascii=False + utf-8 编码会抛 UnicodeEncodeError → 500。

    这不是某个字段缺校验:任何会触发 422 的字符串字段都中招(含未认证的公开签到端点)。
    所以在这里统一修,而不是逐字段打补丁。

    同时不再回显 `input`/`ctx`:回显请求原始内容既是崩溃根因,也是不必要的信息放大
    (攻击者提交的内容被服务端原样反射)。前端 apiErrorDetail 只读 detail[].msg,不依赖它们;
    `loc`/`msg`/`type` 保留,足够定位字段。
"""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    safe_errors = [
        {
            "loc": list(err.get("loc", ())),
            "msg": str(err.get("msg", "")),
            "type": err.get("type", ""),
        }
        for err in exc.errors()
    ]
    # msg 极少数情况下可能间接含用户输入片段:按需把无法 UTF-8 编码的字符替换掉,
    # 保证无论如何都能产出合法响应(而不是再次 500)
    for err in safe_errors:
        err["msg"] = err["msg"].encode("utf-8", errors="replace").decode("utf-8")
    return JSONResponse(status_code=422, content={"detail": safe_errors})
