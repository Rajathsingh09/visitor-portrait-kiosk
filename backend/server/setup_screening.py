"""Install the pinned CPU models used by the kiosk's offline photo screening."""
from hashlib import sha256
from io import BytesIO
from urllib.request import urlopen
from zipfile import ZipFile

from backend.config.environment import PROJECT_ROOT

CONTENT_REVISION = "db752a00ee2d3888ab04ad05bd8e2540372f2cca"
CONTENT_SOURCE = f"https://huggingface.co/NotSoCompany/notsosafety-vision-small/resolve/{CONTENT_REVISION}"
CONTENT_MODEL = "s1-v3-small.int8.onnx"
CONTENT_SHA256 = "cd1c8a59546eb4a25a3288b5869fd56bc6964a9690a83e014dd915a007557af0"
OCR_WHEEL = (
    "https://files.pythonhosted.org/packages/ba/12/1e5497183bdbe782dbb91bad1d0d2297dba4d2831b2652657f7517bfc6df/"
    "rapidocr_onnxruntime-1.4.4-py3-none-any.whl"
)
OCR_SHA256 = "971d7d5f223a7a808662229df1ef69893809d8457d834e6373d3854bc1782cbf"
OCR_FILES = ("ch_PP-OCRv4_det_infer.onnx", "ch_PP-OCRv4_rec_infer.onnx")


def download(url, digest=None):
    with urlopen(url, timeout=90) as response:
        data = response.read()
    if digest and sha256(data).hexdigest() != digest:
        raise ValueError(f"Downloaded file failed checksum verification: {url}")
    return data


def save(directory, name, data):
    destination = directory / name
    pending = destination.with_suffix(destination.suffix + ".part")
    pending.write_bytes(data)
    pending.replace(destination)


def main():
    directory = PROJECT_ROOT / "assets" / "models" / "screening"
    directory.mkdir(parents=True, exist_ok=True)
    model = directory / CONTENT_MODEL
    if not model.is_file() or sha256(model.read_bytes()).hexdigest() != CONTENT_SHA256:
        save(directory, model.name, download(f"{CONTENT_SOURCE}/onnx/{model.name}", CONTENT_SHA256))
    for name, upstream in {
        "content-model.json": "onnx/s1-v3-small.json",
        "content-LICENSE.txt": "LICENSE",
        "content-NOTICE.txt": "NOTICE",
        "content-CREDITS.jsonl.gz": "CREDITS.jsonl.gz",
    }.items():
        if not (directory / name).is_file():
            save(directory, name, download(f"{CONTENT_SOURCE}/{upstream}"))
    if not all((directory / name).is_file() for name in OCR_FILES):
        with ZipFile(BytesIO(download(OCR_WHEEL, OCR_SHA256))) as archive:
            for name in OCR_FILES:
                save(directory, name, archive.read(f"rapidocr_onnxruntime/models/{name}"))
    if not (directory / "ocr-LICENSE.txt").is_file():
        save(directory, "ocr-LICENSE.txt", download("https://www.apache.org/licenses/LICENSE-2.0.txt"))
    print(f"Local content and text screening models are installed in {directory}")


if __name__ == "__main__":
    main()
