"""The few GPU operations the scanner needs, as Vulkan compute shaders (through wgpu).

Everything is a 2-D float32 matrix. Needs only numpy, safetensors and wgpu: no PyTorch.
"""
import os

import numpy as np
import wgpu

GROUP = 64                                   # invocations per workgroup

HEAD = """
struct Size { a: u32, b: u32, c: u32, d: u32 }
@group(0) @binding(0) var<uniform> size: Size;
"""


def declare(inputs, kind="f32"):
    lines = [f"@group(0) @binding({i + 1}) var<storage, read> in{i}: array<{kind}>;" for i in range(inputs)]
    lines.append(f"@group(0) @binding({inputs + 1}) var<storage, read_write> out: array<{kind}>;")
    return HEAD + "\n".join(lines)


SHADERS = {
    # out[a, c] = in0[a, b] @ in1[b, c] + in2[c]. b and c are multiples of 4, the buffer of a has its
    # rows padded to a multiple of 4. Each invocation fills 4 rows x 4 columns from 4x4 blocks.
    # size.d = first row of this piece.
    "matmul": (3, """
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
  let row = size.d + id.y * 4u; let col = id.x * 4u;
  if (row >= size.a || col >= size.c) { return; }
  let inner = size.b / 4u; let wide = size.c / 4u; let column = col / 4u;
  var r0 = vec4<f32>(0.0); var r1 = vec4<f32>(0.0); var r2 = vec4<f32>(0.0); var r3 = vec4<f32>(0.0);
  for (var k = 0u; k < inner; k++) {
    let a0 = in0[row * inner + k]; let a1 = in0[(row + 1u) * inner + k];
    let a2 = in0[(row + 2u) * inner + k]; let a3 = in0[(row + 3u) * inner + k];
    let b0 = in1[(4u * k) * wide + column]; let b1 = in1[(4u * k + 1u) * wide + column];
    let b2 = in1[(4u * k + 2u) * wide + column]; let b3 = in1[(4u * k + 3u) * wide + column];
    r0 += a0.x * b0 + a0.y * b1 + a0.z * b2 + a0.w * b3;
    r1 += a1.x * b0 + a1.y * b1 + a1.z * b2 + a1.w * b3;
    r2 += a2.x * b0 + a2.y * b1 + a2.z * b2 + a2.w * b3;
    r3 += a3.x * b0 + a3.y * b1 + a3.z * b2 + a3.w * b3;
  }
  let shift = in2[column];
  out[row * wide + column] = r0 + shift;
  out[(row + 1u) * wide + column] = r1 + shift;
  out[(row + 2u) * wide + column] = r2 + shift;
  out[(row + 3u) * wide + column] = r3 + shift;
}"""),
    # length of each row of in0 (size.c = 0), or of in0 - in1 (size.c = 1)
    "norms": (2, """
@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
  let row = id.x; let n = size.b;
  if (row >= size.a) { return; }
  let sub = f32(size.c);
  var total = 0.0;
  for (var i = 0u; i < n; i++) { let v = in0[row * n + i] - sub * in1[row * n + i]; total += v * v; }
  out[row] = sqrt(total);
}"""),
    # layer norm over each row of width b; in1 = gain, in2 = shift
    "layernorm": (3, """
@compute @workgroup_size(1)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
  let row = id.x; let n = size.b;
  if (row >= size.a) { return; }
  var mean = 0.0;
  for (var i = 0u; i < n; i++) { mean += in0[row * n + i]; }
  mean /= f32(n);
  var spread = 0.0;
  for (var i = 0u; i < n; i++) { let v = in0[row * n + i] - mean; spread += v * v; }
  let scale = inverseSqrt(spread / f32(n) + 1e-5);
  for (var i = 0u; i < n; i++) { out[row * n + i] = (in0[row * n + i] - mean) * scale * in1[i] + in2[i]; }
}"""),
    "add": (2, """
@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) id: vec3<u32>, @builtin(num_workgroups) groups: vec3<u32>) {
  let i = id.x + id.y * groups.x * 64u;
  if (i < size.a) { out[i] = in0[i] + in1[i]; }
}"""),
    "quick_gelu": (1, """
@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) id: vec3<u32>, @builtin(num_workgroups) groups: vec3<u32>) {
  let i = id.x + id.y * groups.x * 64u;
  if (i < size.a) { let x = in0[i]; out[i] = x / (1.0 + exp(-1.702 * x)); }
}"""),
    # the exact gelu x * Phi(x), with erf from Abramowitz and Stegun 7.1.26
    "gelu": (1, """
@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) id: vec3<u32>, @builtin(num_workgroups) groups: vec3<u32>) {
  let i = id.x + id.y * groups.x * 64u;
  if (i >= size.a) { return; }
  let x = in0[i]; let z = abs(x) * 0.70710678118;
  let t = 1.0 / (1.0 + 0.3275911 * z);
  let poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))));
  let erf = sign(x) * (1.0 - poly * exp(-z * z));
  out[i] = 0.5 * x * (1.0 + erf);
}"""),
    # causal self-attention. rows are (batch, position): size = rows, sequence length, heads, head width
    "attention": (3, """
@compute @workgroup_size(8)
fn main(@builtin(global_invocation_id) id: vec3<u32>, @builtin(num_workgroups) groups: vec3<u32>) {
  let n = id.x + id.y * groups.x * 8u;
  let seq = size.b; let heads = size.c; let dim = size.d; let width = heads * dim;
  if (n >= size.a * heads) { return; }
  let row = n / heads; let head = n % heads;
  let at = row % seq; let first = row - at;
  var score: array<f32, 77>;
  var top = -3.4e38;
  for (var j = 0u; j <= at; j++) {
    var s = 0.0;
    for (var i = 0u; i < dim; i++) {
      s += in0[row * width + head * dim + i] * in1[(first + j) * width + head * dim + i];
    }
    score[j] = s * inverseSqrt(f32(dim));
    top = max(top, score[j]);
  }
  var total = 0.0;
  for (var j = 0u; j <= at; j++) { score[j] = exp(score[j] - top); total += score[j]; }
  for (var i = 0u; i < dim; i++) {
    var s = 0.0;
    for (var j = 0u; j <= at; j++) { s += score[j] * in2[(first + j) * width + head * dim + i]; }
    out[row * width + head * dim + i] = s / total;
  }
}"""),
}


class Matrix:
    def __init__(self, gpu, rows, cols, data=None):
        self.rows, self.cols = rows, cols
        room = (rows + 3) // 4 * 4
        usage = wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC | wgpu.BufferUsage.COPY_DST
        if data is None:
            self.buffer = gpu.device.create_buffer(size=room * cols * 4, usage=usage)
        else:
            full = np.zeros((room, cols), dtype=np.float32)
            full[:rows] = data
            self.buffer = gpu.device.create_buffer_with_data(data=full, usage=usage)


class Gpu:
    def __init__(self, name=None):
        name = name or os.environ.get("VK_DEVICE_NAME", "")
        adapters = [a for a in wgpu.gpu.enumerate_adapters_sync()
                    if a.info["backend_type"] == "Vulkan" and name.lower() in a.info["device"].lower()]
        adapters.sort(key=lambda a: a.info["adapter_type"] != "DiscreteGPU")
        if not adapters:
            raise SystemExit(f"no Vulkan device matching {name!r}")
        self.name = adapters[0].info["device"]
        limits = adapters[0].limits
        self.device = adapters[0].request_device_sync(required_limits={
            key: limits[key] for key in ("max-storage-buffer-binding-size", "max-buffer-size")})
        self.pipelines = {}
        self.encoder = None

    def matrix(self, data):
        data = np.atleast_2d(np.asarray(data, dtype=np.float32))
        return Matrix(self, *data.shape, data=data)

    def write(self, m, data):
        """Replace a matrix's contents, after the work already queued."""
        full = np.zeros(((m.rows + 3) // 4 * 4, m.cols), dtype=np.float32)
        full[:m.rows] = data
        self.flush()
        self.device.queue.write_buffer(m.buffer, 0, full)

    def flush(self):
        if self.encoder is not None:
            self.device.queue.submit([self.encoder.finish()])
            self.encoder = None

    def wait(self):
        """Finish the queued work. Only then is the memory of dropped buffers free again."""
        self.flush()
        self.device.queue.on_submitted_work_done_sync()

    def read(self, m):
        self.flush()
        raw = self.device.queue.read_buffer(m.buffer)
        return np.frombuffer(raw, dtype=np.float32)[:m.rows * m.cols].reshape(m.rows, m.cols).copy()

    def run(self, name, size, inputs, output, groups):
        if name not in self.pipelines:
            count, body = SHADERS[name]
            module = self.device.create_shader_module(code=declare(count, "vec4<f32>" if name == "matmul" else "f32") + body)
            self.pipelines[name] = self.device.create_compute_pipeline(
                layout="auto", compute={"module": module, "entry_point": "main"})
        pipeline = self.pipelines[name]
        uniform = self.device.create_buffer_with_data(
            data=np.array(list(size) + [0] * (4 - len(size)), dtype=np.uint32),
            usage=wgpu.BufferUsage.UNIFORM)
        buffers = [uniform] + [m.buffer for m in inputs] + [output.buffer]
        # a shader that never reads "size" or an input would drop its binding; all of ours use all
        bind = self.device.create_bind_group(
            layout=pipeline.get_bind_group_layout(0),
            entries=[{"binding": i, "resource": {"buffer": b}} for i, b in enumerate(buffers)])
        if self.encoder is None:
            self.encoder = self.device.create_command_encoder()
        step = self.encoder.begin_compute_pass()
        step.set_pipeline(pipeline)
        step.set_bind_group(0, bind)
        step.dispatch_workgroups(*groups)
        step.end()
        return output

    # --- operations -------------------------------------------------------

    def matmul(self, a, b, bias=None, piece=256):
        """a @ b + bias. Sent in row pieces so no single job runs long enough to trip the watchdog."""
        assert a.cols == b.rows and a.cols % 4 == 0 and b.cols % 4 == 0
        out = Matrix(self, a.rows, b.cols)
        if bias is None:
            bias = self.matrix(np.zeros((1, b.cols), dtype=np.float32))
        for first in range(0, a.rows, piece):
            end = min(first + piece, a.rows)
            self.run("matmul", (end, a.cols, b.cols, first), [a, b, bias], out,
                     ((b.cols // 4 + 7) // 8, ((end - first + 3) // 4 + 7) // 8, 1))
            if a.rows > piece:
                self.flush()
        return out

    def _each(self, name, size, inputs, output, total, per_group):
        groups = (total + per_group - 1) // per_group
        width = min(groups, 4096)
        return self.run(name, size, inputs, output, (width, (groups + width - 1) // width, 1))

    def norms(self, a, b=None):
        """Length of each row of a (or of a - b), as a numpy vector."""
        out = Matrix(self, a.rows, 1)
        self.run("norms", (a.rows, a.cols, 0 if b is None else 1), [a, a if b is None else b], out,
                 ((a.rows + 63) // 64, 1, 1))
        return self.read(out)[:, 0]

    def layernorm(self, x, gain, shift):
        out = Matrix(self, x.rows, x.cols)
        return self.run("layernorm", (x.rows, x.cols), [x, gain, shift], out, (x.rows, 1, 1))

    def add(self, a, b):
        out = Matrix(self, a.rows, a.cols)
        return self._each("add", (a.rows * a.cols,), [a, b], out, a.rows * a.cols, GROUP)

    def quick_gelu(self, a):
        out = Matrix(self, a.rows, a.cols)
        return self._each("quick_gelu", (a.rows * a.cols,), [a], out, a.rows * a.cols, GROUP)

    def gelu(self, a):
        out = Matrix(self, a.rows, a.cols)
        return self._each("gelu", (a.rows * a.cols,), [a], out, a.rows * a.cols, GROUP)

    def attention(self, q, k, v, seq, heads):
        out = Matrix(self, q.rows, q.cols)
        return self._each("attention", (q.rows, seq, heads, q.cols // heads), [q, k, v], out,
                          q.rows * heads, 8)
