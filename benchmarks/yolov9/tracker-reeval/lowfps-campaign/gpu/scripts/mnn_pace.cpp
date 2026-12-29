// Paced MNN-OpenCL embedder for the CPU-cost question. One process = one batch size P.
// Events arrive at RATE per second; each event embeds P crops as one batch.
// Reports CPU ms per crop (process user/sys, incl. driver threads), per-phase main-thread CPU,
// latency per event, and the idle CPU cost of holding the GPU context open.
//
// usage: mnn_pace MODEL.mnn P PRECISION(low|normal) GPUMODE RATES(e.g. 2,5,10,20) SECS
//                 CMDBUF(0|1) PREP(host|gpu) CACHE OUT_JSONL [FRAME.bgr W H BOXES.f32] [INPUT.f32]
//   PREP=host: the bench hands MNN ready float NCHW crops (crop prep cost measured separately).
//   PREP=gpu : the CPU hands over the uint8 BGR frame + boxes; an OpenCL kernel crops, resizes
//              (OpenCV INTER_LINEAR rule) and normalises into a host-mapped buffer MNN reads.
//   Wait policy for MNN's blocking output read: env MNNCB_WAIT (see patch_mnn_cmdbuf.py).
#include <MNN/Interpreter.hpp>
#include <MNN/Tensor.hpp>
#define CL_TARGET_OPENCL_VERSION 300
#include <CL/cl.h>
#include <dlfcn.h>
#include <sys/resource.h>
#include <time.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <memory>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

extern "C" void mnncb_begin();
extern "C" int mnncb_end();
extern "C" int mnncb_replay();

using clk = std::chrono::steady_clock;
static double now_s() { return std::chrono::duration<double>(clk::now().time_since_epoch()).count(); }
struct Cpu { double u, s; };
static Cpu cpu_self() { rusage r; getrusage(RUSAGE_SELF, &r); return {r.ru_utime.tv_sec + r.ru_utime.tv_usec / 1e6, r.ru_stime.tv_sec + r.ru_stime.tv_usec / 1e6}; }
static double cpu_thread() { rusage r; getrusage(RUSAGE_THREAD, &r); return r.ru_utime.tv_sec + r.ru_utime.tv_usec / 1e6 + r.ru_stime.tv_sec + r.ru_stime.tv_usec / 1e6; }
static double pct(std::vector<double> v, double p) { if (v.empty()) return -1; std::sort(v.begin(), v.end()); return v[std::min(v.size() - 1, (size_t)(p / 100 * v.size()))]; }
static double gpu_util() { std::ifstream f("/sys/class/misc/mali0/device/utilisation"); double v = -1; f >> v; return v; }

// ---------------- minimal OpenCL (own context) for the GPU prep kernel ----------------
#define CLF(name) static decltype(&::name) p_##name;
CLF(clGetPlatformIDs) CLF(clGetDeviceIDs) CLF(clCreateContext) CLF(clCreateCommandQueueWithProperties) CLF(clCreateProgramWithSource)
CLF(clBuildProgram) CLF(clCreateKernel) CLF(clCreateBuffer) CLF(clSetKernelArg) CLF(clEnqueueNDRangeKernel) CLF(clEnqueueMapBuffer)
CLF(clEnqueueUnmapMemObject) CLF(clFinish) CLF(clReleaseMemObject) CLF(clGetProgramBuildInfo) CLF(clEnqueueWriteBuffer) CLF(clFlush)
CLF(clWaitForEvents) CLF(clReleaseEvent)
static const char* kPrep = R"CL(
__kernel void prep(__global const uchar* frame, int fw, int fh, __global const int4* boxes, __global float* out) {
  int x = get_global_id(0), y = get_global_id(1), b = get_global_id(2);
  int4 bx = boxes[b];                      // x, y, w, h already clipped to the frame
  float scx = (float)bx.z / 128.0f, scy = (float)bx.w / 256.0f;
  float fx = (x + 0.5f) * scx - 0.5f, fy = (y + 0.5f) * scy - 0.5f;
  int sx = (int)floor(fx), sy = (int)floor(fy); fx -= sx; fy -= sy;
  if (sx < 0) { fx = 0; sx = 0; } if (sx >= bx.z - 1) { fx = 0; sx = bx.z - 1; }
  if (sy < 0) { fy = 0; sy = 0; } if (sy >= bx.w - 1) { fy = 0; sy = bx.w - 1; }
  int sx1 = min(sx + 1, bx.z - 1), sy1 = min(sy + 1, bx.w - 1);
  const float mean[3] = {0.485f, 0.456f, 0.406f}, istd[3] = {1.f / 0.229f, 1.f / 0.224f, 1.f / 0.225f};
  for (int c = 0; c < 3; c++) {            // out channel c (RGB) reads BGR channel 2-c
    int ch = 2 - c;
    float p00 = frame[((bx.y + sy) * fw + bx.x + sx) * 3 + ch],  p01 = frame[((bx.y + sy) * fw + bx.x + sx1) * 3 + ch];
    float p10 = frame[((bx.y + sy1) * fw + bx.x + sx) * 3 + ch], p11 = frame[((bx.y + sy1) * fw + bx.x + sx1) * 3 + ch];
    float v = (p00 * (1 - fx) + p01 * fx) * (1 - fy) + (p10 * (1 - fx) + p11 * fx) * fy;
    out[((b * 3 + c) * 256 + y) * 128 + x] = (v / 255.0f - mean[c]) * istd[c];
  }
}
)CL";
struct Prep {
  cl_context ctx; cl_command_queue q; cl_kernel k; cl_mem out, boxes; int P;
  bool init(int P_) {
    P = P_;
    void* h = dlopen("libOpenCL.so.1", RTLD_NOW); if (!h) return false;
#define L(name) p_##name = (decltype(p_##name))dlsym(h, #name); if (!p_##name) { fprintf(stderr, "no %s\n", #name); return false; }
    L(clGetPlatformIDs) L(clGetDeviceIDs) L(clCreateContext) L(clCreateCommandQueueWithProperties) L(clCreateProgramWithSource)
    L(clBuildProgram) L(clCreateKernel) L(clCreateBuffer) L(clSetKernelArg) L(clEnqueueNDRangeKernel) L(clEnqueueMapBuffer)
    L(clEnqueueUnmapMemObject) L(clFinish) L(clReleaseMemObject) L(clGetProgramBuildInfo) L(clEnqueueWriteBuffer) L(clFlush)
    L(clWaitForEvents) L(clReleaseEvent)
    cl_platform_id pl; cl_device_id d; cl_int e;
    p_clGetPlatformIDs(1, &pl, nullptr); p_clGetDeviceIDs(pl, CL_DEVICE_TYPE_GPU, 1, &d, nullptr);
    ctx = p_clCreateContext(nullptr, 1, &d, nullptr, nullptr, &e); if (e) return false;
    q = p_clCreateCommandQueueWithProperties(ctx, d, nullptr, &e); if (e) return false;
    auto prog = p_clCreateProgramWithSource(ctx, 1, &kPrep, nullptr, &e);
    if (p_clBuildProgram(prog, 1, &d, "-cl-fast-relaxed-math", nullptr, nullptr)) {
      char log[4096]; p_clGetProgramBuildInfo(prog, d, CL_PROGRAM_BUILD_LOG, sizeof(log), log, nullptr); fprintf(stderr, "%s\n", log); return false;
    }
    k = p_clCreateKernel(prog, "prep", &e); if (e) return false;
    out = p_clCreateBuffer(ctx, CL_MEM_READ_WRITE | CL_MEM_ALLOC_HOST_PTR, (size_t)P * 3 * 256 * 128 * 4, nullptr, &e); if (e) return false;
    boxes = p_clCreateBuffer(ctx, CL_MEM_READ_ONLY | CL_MEM_ALLOC_HOST_PTR, (size_t)P * 16, nullptr, &e); if (e) return false;
    return true;
  }
  // returns mapped pointer to P NCHW float crops (caller unmaps with done())
  float* run(const uint8_t* frame, int fw, int fh, const int* bx) {
    cl_int e;
    // zero-copy import of the caller's frame memory (a decoder's output buffer in real use)
    cl_mem fr = p_clCreateBuffer(ctx, CL_MEM_READ_ONLY | CL_MEM_USE_HOST_PTR, (size_t)fw * fh * 3, (void*)frame, &e);
    p_clEnqueueWriteBuffer(q, boxes, CL_FALSE, 0, (size_t)P * 16, bx, 0, nullptr, nullptr);
    p_clSetKernelArg(k, 0, sizeof(cl_mem), &fr); p_clSetKernelArg(k, 1, sizeof(int), &fw); p_clSetKernelArg(k, 2, sizeof(int), &fh);
    p_clSetKernelArg(k, 3, sizeof(cl_mem), &boxes); p_clSetKernelArg(k, 4, sizeof(cl_mem), &out);
    size_t g[3] = {128, 256, (size_t)P}, l[3] = {16, 4, 1};
    p_clEnqueueNDRangeKernel(q, k, 3, nullptr, g, l, 0, nullptr, nullptr);
    cl_event ev;
    void* m = p_clEnqueueMapBuffer(q, out, CL_FALSE, CL_MAP_READ, 0, (size_t)P * 3 * 256 * 128 * 4, 0, nullptr, &ev, &e);
    p_clFlush(q); p_clWaitForEvents(1, &ev); p_clReleaseEvent(ev);
    p_clReleaseMemObject(fr);
    return (float*)m;
  }
  void done(float* m) { p_clEnqueueUnmapMemObject(q, out, m, 0, nullptr, nullptr); p_clFlush(q); }
};

int main(int argc, char** argv) {
  if (argc < 11) { fprintf(stderr, "args, see header\n"); return 2; }
  std::string model = argv[1]; int P = atoi(argv[2]); std::string prec = argv[3]; int gmode = atoi(argv[4]);
  std::vector<double> rates; { std::stringstream ss(argv[5]); std::string t; while (std::getline(ss, t, ',')) rates.push_back(atof(t.c_str())); }
  double secs = atof(argv[6]); bool cmdbuf = atoi(argv[7]); std::string prep = argv[8]; std::string cache = argv[9]; std::string outp = argv[10];
  const char* waitEnv = getenv("MNNCB_WAIT"); std::string wait = waitEnv ? waitEnv : "block";
  FILE* jo = fopen(outp.c_str(), "a");

  std::vector<uint8_t> frame; int fw = 0, fh = 0; std::vector<int> boxes;
  std::vector<float> input((size_t)P * 3 * 256 * 128);
  if (prep == "gpu") {
    fw = atoi(argv[12]); fh = atoi(argv[13]);
    frame.resize((size_t)fw * fh * 3); std::ifstream f(argv[11], std::ios::binary); f.read((char*)frame.data(), frame.size());
    std::vector<float> b(8 * 4); std::ifstream fb(argv[14], std::ios::binary); fb.read((char*)b.data(), b.size() * 4);
    for (int i = 0; i < P; i++) {  // same clipping as the reference crops: int(), clamp start to 0, end to frame
      int x = (int)b[i * 4], y = (int)b[i * 4 + 1], w = (int)b[i * 4 + 2], h = (int)b[i * 4 + 3];
      int x0 = std::max(x, 0), y0 = std::max(y, 0), x1 = std::min(x + w, fw), y1 = std::min(y + h, fh);
      boxes.insert(boxes.end(), {x0, y0, x1 - x0, y1 - y0});
    }
  } else {
    std::ifstream f(argv[argc - 1], std::ios::binary); f.read((char*)input.data(), input.size() * 4);
  }

  double t0 = now_s();
  std::shared_ptr<MNN::Interpreter> net(MNN::Interpreter::createFromFile(model.c_str()));
  net->setCacheFile(cache.c_str());
  MNN::ScheduleConfig cfg; MNN::BackendConfig bc;
  cfg.type = MNN_FORWARD_OPENCL; cfg.backupType = MNN_FORWARD_CPU; cfg.numThread = gmode;
  bc.precision = prec == "low" ? MNN::BackendConfig::Precision_Low : MNN::BackendConfig::Precision_Normal;
  cfg.backendConfig = &bc;
  auto sess = net->createSession(cfg); net->updateCacheFile(sess);
  double load_ms = (now_s() - t0) * 1000;
  auto ti = net->getSessionInput(sess, nullptr); auto to = net->getSessionOutput(sess, nullptr);
  MNN::Tensor hin(ti, MNN::Tensor::CAFFE); MNN::Tensor hout(to, MNN::Tensor::CAFFE);
  Prep gp; if (prep == "gpu" && !gp.init(P)) { fprintf(stderr, "prep init failed\n"); return 3; }

  // per-phase main-thread CPU accumulators (seconds)
  double ph_prep = 0, ph_in = 0, ph_run = 0, ph_out = 0;
  bool replay = false;  // set once the command buffer is recorded
  auto event = [&](bool count) {
    double c0 = cpu_thread();
    float* src = input.data(); float* mapped = nullptr;
    if (prep == "gpu") { mapped = gp.run(frame.data(), fw, fh, boxes.data()); src = mapped; }
    double c1 = cpu_thread();
    if (src != input.data()) {  // hand the mapped buffer to MNN without a CPU copy of our own
      std::unique_ptr<MNN::Tensor> w(MNN::Tensor::create(ti->shape(), halide_type_of<float>(), src, MNN::Tensor::CAFFE));
      ti->copyFromHostTensor(w.get());
    } else {
      std::memcpy(hin.host<float>(), src, input.size() * 4); ti->copyFromHostTensor(&hin);
    }
    if (mapped) gp.done(mapped);
    double c2 = cpu_thread();
    if (replay) mnncb_replay(); else net->runSession(sess);
    double c3 = cpu_thread();
    to->copyToHostTensor(&hout);
    double c4 = cpu_thread();
    if (count) { ph_prep += c1 - c0; ph_in += c2 - c1; ph_run += c3 - c2; ph_out += c4 - c3; }
  };
  event(false);
  double first_ms = 0;
  int recorded = 0;
  if (cmdbuf) {
    mnncb_begin(); net->runSession(sess); recorded = mnncb_end();
    if (recorded <= 0) { fprintf(jo, "{\"route\":\"mnn-pace\",\"P\":%d,\"cmdbuf\":1,\"error\":\"record failed %d\"}\n", P, recorded); fclose(jo); return 4; }
    replay = true;
    // self-check: replay really recomputes (zero input must change the output, real input must restore it)
    if (prep == "host") {
      event(false); std::vector<float> a(hout.host<float>(), hout.host<float>() + hout.elementSize());
      std::vector<float> keep = input; std::fill(input.begin(), input.end(), 0.f);
      event(false); std::vector<float> z(hout.host<float>(), hout.host<float>() + hout.elementSize());
      input = keep; event(false);
      double dz = 0, dr = 0;
      for (size_t i = 0; i < a.size(); i++) { dz = std::max(dz, (double)std::fabs(a[i] - z[i])); dr = std::max(dr, (double)std::fabs(a[i] - hout.host<float>()[i])); }
      fprintf(jo, "{\"route\":\"mnn-pace\",\"kind\":\"replay-selfcheck\",\"P\":%d,\"maxdiff_zero_input\":%.4f,\"maxdiff_restored\":%.6f}\n", P, dz, dr);
    }
  }
  { double a = now_s(); event(false); first_ms = (now_s() - a) * 1000; }
  for (int i = 0; i < 10; i++) event(false);
  // accuracy: output of the last event vs reference (written for the driver script)
  { std::ofstream o(outp + ".P" + std::to_string(P) + ".cb" + std::to_string((int)cmdbuf) + "." + prep + ".f32", std::ios::binary); o.write((char*)hout.host<float>(), hout.elementSize() * 4); }

  auto emit = [&](const char* kind, double rate, int events, double wall, Cpu c0, Cpu c1, std::vector<double>& lat, std::vector<double>& util) {
    double crops = (double)events * P, us = c1.u - c0.u, sy = c1.s - c0.s;
    double um = 0; int un = 0; for (double v : util) if (v >= 0) { um += v; un++; }
    fprintf(jo, "{\"route\":\"mnn-pace\",\"kind\":\"%s\",\"P\":%d,\"precision\":\"%s\",\"gpumode\":%d,\"cmdbuf\":%d,\"recorded_cmds\":%d,"
                "\"prep\":\"%s\",\"wait\":\"%s\",\"rate_events_per_s\":%.1f,\"events\":%d,\"wall_s\":%.2f,"
                "\"cpu_ms_per_crop\":%.3f,\"cpu_user_ms_per_crop\":%.3f,\"cpu_sys_ms_per_crop\":%.3f,\"cpu_ms_per_event\":%.3f,"
                "\"cores_avg\":%.4f,\"lat_p50_ms\":%.2f,\"lat_p95_ms\":%.2f,\"lat_max_ms\":%.2f,\"gpu_util_mean\":%.1f,"
                "\"main_thread_ms_per_crop\":{\"prep\":%.3f,\"copy_in\":%.3f,\"run_enqueue\":%.3f,\"copy_out_wait\":%.3f},"
                "\"load_ms\":%.0f,\"first_event_ms\":%.1f}\n",
            kind, P, prec.c_str(), gmode, (int)cmdbuf, recorded, prep.c_str(), wait.c_str(), rate, events, wall,
            events ? (us + sy) * 1000 / crops : 0, events ? us * 1000 / crops : 0, events ? sy * 1000 / crops : 0,
            events ? (us + sy) * 1000 / events : 0, (us + sy) / wall, pct(lat, 50), pct(lat, 95), pct(lat, 100),
            un ? um / un : -1, events ? ph_prep * 1000 / crops : 0, events ? ph_in * 1000 / crops : 0,
            events ? ph_run * 1000 / crops : 0, events ? ph_out * 1000 / crops : 0, load_ms, first_ms);
    fflush(jo);
  };
  // idle cost: context and session open, no work
  {
    std::vector<double> lat, util; Cpu c0 = cpu_self(); double a = now_s();
    for (int i = 0; i < (int)std::max(1.0, secs / 2); i++) { std::this_thread::sleep_for(std::chrono::seconds(1)); util.push_back(gpu_util()); }
    emit("idle", 0, 0, now_s() - a, c0, cpu_self(), lat, util);
    Cpu c1 = cpu_self();
    fprintf(jo, "{\"route\":\"mnn-pace\",\"kind\":\"idle-cpu\",\"P\":%d,\"cmdbuf\":%d,\"idle_cores\":%.5f}\n", P, (int)cmdbuf, ((c1.u - c0.u) + (c1.s - c0.s)) / (now_s() - a));
  }
  for (double rate : rates) {
    ph_prep = ph_in = ph_run = ph_out = 0;
    std::vector<double> lat, util; int n = 0;
    double period = rate > 0 ? 1.0 / rate : 0; Cpu c0 = cpu_self(); double a = now_s(), nxt = a, end = a + secs, lastU = a;
    while (true) {
      double t = now_s(); if (t >= end) break;
      if (period > 0 && t < nxt) { std::this_thread::sleep_for(std::chrono::duration<double>(std::min(nxt - t, end - t))); continue; }
      double s = now_s(); event(true); lat.push_back((now_s() - s) * 1000); n++;
      if (period > 0) nxt = std::max(nxt + period, s);
      if (now_s() - lastU > 0.5) { util.push_back(gpu_util()); lastU = now_s(); }
    }
    emit("paced", rate, n, now_s() - a, c0, cpu_self(), lat, util);
  }
  fclose(jo);
  return 0;
}
