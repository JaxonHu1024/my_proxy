import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from build import OUTPUT, build


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def publish(read_url, put_url):
    if not read_url and not put_url:
        print("未设置手机订阅端点，仅保留仓库内的成品。")
        return
    for address in (read_url, put_url):
        parsed = urlsplit(address)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.fragment:
            raise ValueError("需要同时设置有效的 HTTPS 读写地址")
    build(check=True)
    content = OUTPUT.read_bytes()
    client = build_opener(NoRedirect)

    def current():
        request = Request(read_url, headers={"Cache-Control": "no-cache"})
        with client.open(request, timeout=25) as response:
            return response.read(len(content) + 1)

    try:
        if current() == content:
            print("订阅内容未变化，跳过上传。")
            return
    except HTTPError as error:
        if error.code != 404:
            raise
    request = Request(put_url, method="PUT", data=content,
                      headers={"Content-Type": "text/plain; charset=utf-8"})
    with client.open(request, timeout=25) as response:
        if response.status not in (200, 201, 204):
            raise ValueError("上传未完成")
    if current() != content:
        raise ValueError("订阅内容校验失败")
    print("订阅已更新，读回内容一致。")


if __name__ == "__main__":
    try:
        publish(os.getenv("CONFIG_READ_URL", ""), os.getenv("CONFIG_PUT_URL", ""))
    except HTTPError as error:
        raise SystemExit(f"订阅请求失败，HTTP {error.code}") from None
    except (OSError, URLError, ValueError) as error:
        raise SystemExit(f"订阅发布失败，请检查端点、文件和权限（{type(error).__name__}）") from None
