const $ = id => document.getElementById(id);
const files = [];
const form = $("form");
const names = ["low", "high", "actual", "unit", "bd_suffix", "start", "direction"];
const labels = {queued:"解析待ち", analyzing:"解析中", review:"確認待ち", confirmed:"確認済み", failed:"解析できませんでした"};
const token = document.querySelector('meta[name="salta-token"]').content;
let selected, running = false, finished = false, saved = false, dragDepth = 0;
const field = key => form.elements.namedItem(key);

function addPhotos(incoming) {
  const rejected = [];
  for (const file of incoming) {
    if (!/\.(jpeg?|png)$/i.test(file.name) || file.size > 30*1024*1024 || !file.size) {
      rejected.push(file.name);
      continue;
    }
    const photo = {file, url:URL.createObjectURL(file), state:"queued"};
    files.push(photo);
    finished = saved = false;
  }
  $("notice").hidden = !rejected.length;
  $("notice").textContent = "追加できませんでした（対応形式・30 MB上限を確認） " + rejected.join("、");
  update();
  pump();
}

async function pump() {
  if (running) return;
  running = true;
  try {
    for (let photo; (photo = files.find(item => item.state === "queued"));) {
      photo.state = "analyzing";
      update();
      try {
        const response = await fetch("/analyze", {method:"POST", headers:{"X-Salta-Token":token}, body:photo.file});
        const result = await response.json();
        if (!response.ok) throw new Error(result.error);
        photo.values = {...result.values, start:result.geometry[0], direction:result.geometry[1] ?? ""};
        showDialCrop(photo, result);
        photo.needsGeometry = !["225","270"].includes(photo.values.start) || photo.values.direction !== "clockwise";
        photo.state = "review";
        if (selected === photo) populate();
      } catch (error) {
        photo.error = error.message || "写真を解析できませんでした。";
        photo.state = "failed";
      }
      update();
    }
  } finally { running = false; }
}

function showDialCrop(photo, result) {
  const image = new Image();
  image.onload = () => {
    const [left,top,right,bottom] = result.box;
    const [width,height] = result.image_size;
    if (image.naturalWidth !== width || image.naturalHeight !== height) return;
    const margin = Math.ceil(Math.max(right-left,bottom-top)*.07);
    const x = Math.max(0,left-margin), y = Math.max(0,top-margin);
    const w = Math.min(width,right+margin)-x, h = Math.min(height,bottom+margin)-y;
    if (w < 1 || h < 1) return;
    const ratio = Math.min(1200 / Math.max(w,h),1);
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1,Math.round(w*ratio));
    canvas.height = Math.max(1,Math.round(h*ratio));
    canvas.getContext("2d").drawImage(image,x,y,w,h,0,0,canvas.width,canvas.height);
    canvas.toBlob(blob => {
      if (!blob) return;
      photo.crop = URL.createObjectURL(blob);
      if (photo.tile) photo.tile.img.src = photo.crop;
      if (selected === photo) $("photo").src = photo.crop;
    },"image/jpeg",.92);
  };
  image.src = photo.url;
}

function populate() {
  if (!selected) return;
  $("photo").src = selected.crop || selected.url;
  $("filename").textContent = selected.file.name;
  for (const key of names) field(key).value = selected.values?.[key] ?? "";
  $("form-error").hidden = true;
}

function select(photo) {
  selected = selected === photo ? undefined : photo;
  finished = false;
  populate();
  update();
}

function positionDetails() {
  const row = $("detail-row");
  row.hidden = !selected;
  if (!selected) return;
  const grid = $("queue");
  const columns = getComputedStyle(grid).gridTemplateColumns.split(" ").length;
  const index = files.indexOf(selected);
  const nextIndex = (Math.floor(index / columns) + 1) * columns;
  const anchor = nextIndex < files.length ? files[nextIndex].tile.button.parentElement :
    nextIndex === files.length ? $("add").parentElement : null;
  if (row.nextElementSibling !== anchor) grid.insertBefore(row, anchor);
}
window.addEventListener("resize", positionDetails);

function update() {
  const started = files.length > 0;
  $("workspace").hidden = !started;
  $("empty").hidden = started;
  [...$("steps").children].forEach((step, i) => {
    if (i === (finished ? 2 : started ? 1 : 0)) step.setAttribute("aria-current","step");
    else step.removeAttribute("aria-current");
  });
  if (!started) return;
  const confirmed = files.filter(photo => photo.state === "confirmed").length;
  const waiting = files.filter(photo => ["queued","analyzing"].includes(photo.state)).length;
  files.forEach(photo => {
    if (!photo.tile) {
      const li = document.createElement("li");
      const button = document.createElement("button");
      const img = new Image();
      img.src = photo.crop || photo.url; img.alt = ""; img.loading = "lazy";
      const label = document.createElement("span");
      const name = document.createElement("b");
      name.textContent = button.title = photo.file.name;
      const state = document.createElement("small");
      label.append(name,state); button.append(img,label); li.append(button); $("queue").insertBefore(li, $("add").parentElement);
      button.addEventListener("click", () => select(photo));
      photo.tile = {button,state,img};
      button.setAttribute("aria-controls","work");
    }
    photo.tile.button.setAttribute("aria-pressed", String(photo === selected));
    photo.tile.state.textContent = labels[photo.state];
  });
  $("status").textContent = `確認済み ${confirmed} / ${files.length}枚` + (waiting ? `　解析中・待ち ${waiting}枚` : "");
  positionDetails();
  $("work").hidden = !selected;
  if (selected) {
    const state = selected.state;
    $("form").hidden = !["review","confirmed"].includes(state);
    $("geometry").hidden = !selected.needsGeometry;
    $("retry").hidden = state !== "failed";
    $("message").textContent = state === "failed" ? selected.error : state === "queued" ? "順番に解析します。写真を追加できます。" : state === "analyzing" ? "解析中です。写真を追加できます。" : "写真と照らし合わせて、必要な箇所を修正してください。";
    const next = files.some(photo => photo !== selected && photo.state === "review");
    $("confirm").textContent = next ? "確認して次の写真へ" : "確認してJSON保存へ";
  }
  $("output").hidden = !confirmed;
  $("output-text").textContent = saved ? `${confirmed}枚分のダウンロードを開始しました。` : `確認済みの${confirmed}枚を保存できます。` + (confirmed > 1 ? " 写真ごとのJSONをZIPにまとめます。" : "");
}

form.addEventListener("input", () => {
  if (!selected?.values) return;
  for (const key of names) selected.values[key] = field(key).value;
  if (selected.state === "confirmed") { selected.state = "review"; saved = false; update(); }
});
form.addEventListener("submit", event => {
  event.preventDefault();
  const v = Object.fromEntries(names.map(key => [key,field(key).value.trim()]));
  const low = Number(v.low), high = Number(v.high), actual = v.actual ? Number(v.actual) : null;
  const error = !Number.isFinite(low) || !Number.isFinite(high) || high <= low ? "最大値は最小値より大きくしてください。" :
    !v.unit ? "単位を入力してください。" :
    actual !== null && (!Number.isFinite(actual) || actual < low || actual > high) ? "針の指示値はレンジ内で入力してください。" :
    !["225","270"].includes(v.start) || v.direction !== "clockwise" ? "写真を確認して目盛の設定を選んでください。" : "";
  $("form-error").hidden = !error;
  $("form-error").textContent = error;
  if (error) return;
  selected.payload = {schema:"salta.viewer.dial-candidate.v1",
    dial:{low,high,unit:v.unit,start:Number(v.start),span:270},
    confirmed_reading:actual,calibration_preview:null,source_image:selected.file.name};
  if (v.bd_suffix) selected.payload.bd_suffix = v.bd_suffix.toUpperCase();
  selected.values = v;
  selected.state = "confirmed";
  saved = false;
  const index = files.indexOf(selected);
  const next = [...files.slice(index+1),...files.slice(0,index)].find(item => item.state === "review");
  if (next) {
    select(next);
    field("low").focus({preventScroll:true});
  } else {
    finished = true;
    update();
    $("download").focus();
    $("output").scrollIntoView({block:"nearest"});
  }
});

$("download").addEventListener("click", async () => {
  const button = $("download");
  const payloads = files.filter(photo => photo.state === "confirmed").map(photo => photo.payload);
  if (!payloads.length) return;
  button.disabled = true;
  try {
    let blob, name;
    if (payloads.length === 1) {
      blob = new Blob([JSON.stringify(payloads[0],null,2)+"\n"], {type:"application/json"});
      name = payloads[0].source_image.replace(/\.[^.]+$/,"")+".json";
    } else {
      const response = await fetch("/archive",{method:"POST",headers:{"X-Salta-Token":token},body:JSON.stringify(payloads)});
      if (!response.ok) throw new Error("ZIPを作成できませんでした。");
      blob = await response.blob();
      name = "Salta-Viewer-JSON.zip";
    }
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url; link.download = name; link.click();
    setTimeout(() => URL.revokeObjectURL(url),30000);
    saved = true;
    update();
  } catch (error) {
    $("output-text").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

$("pick").onclick = $("add").onclick = () => $("files").click();
$("files").onchange = event => { addPhotos(event.target.files); event.target.value = ""; };
$("retry").onclick = () => { selected.state = "queued"; update(); pump(); };
const fileDrag = event => [...event.dataTransfer.types].includes("Files");
window.addEventListener("dragenter", event => {
  if (fileDrag(event)) { event.preventDefault(); dragDepth++; $("dropping").hidden = false; }
});
window.addEventListener("dragover", event => {
  if (fileDrag(event)) { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; }
});
window.addEventListener("dragleave", () => {
  if (dragDepth && --dragDepth === 0) $("dropping").hidden = true;
});
window.addEventListener("drop", event => {
  event.preventDefault(); dragDepth = 0; $("dropping").hidden = true;
  addPhotos(event.dataTransfer.files);
});

update();
