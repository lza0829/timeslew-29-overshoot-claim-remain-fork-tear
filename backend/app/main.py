from __future__ import annotations
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.config import PROJECT_NAME
from app.routers import align, audit, devices, drifts, rules, sources, stamps, steps, slews, syncs
from app.routers.slews import SlewFault
from app.seed import seed_if_empty

seed_if_empty()

app = FastAPI(title=PROJECT_NAME)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
for mod in (devices, sources, syncs, steps, slews, stamps, drifts, align, audit, rules):
    app.include_router(mod.router, prefix="/api")


@app.exception_handler(SlewFault)
def slew_fault_handler(_: Request, exc: SlewFault):
    # 事务已在 db() 上下文回滚；这里只把「半截失败」显式回执给测试侧
    return JSONResponse(status_code=500, content={"detail": str(exc), "回滚": "local 与剩余已回到申请前"})


@app.exception_handler(AssertionError)
def invariant_fault_handler(_: Request, exc: AssertionError):
    # 越界断言失败：过冲臂选错即 local 关系错账，绝不静默
    return JSONResponse(status_code=500, content={"detail": f"拧表越界断言失败: {exc}"})


@app.get("/api/健康")
def health_check():
    return {"产品": PROJECT_NAME, "状态": "正常"}
