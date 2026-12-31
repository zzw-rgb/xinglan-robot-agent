// Moves the Franka Hand to one width. Any byte or EOF on stdin stops it at once.
// usage: rua_hand ip width_m speed_m_s   prints one JSON object per line
#include <franka/exception.h>
#include <franka/gripper.h>
#include <poll.h>
#include <sched.h>
#include <unistd.h>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <future>
#include <string>
#include <thread>
using Clock=std::chrono::steady_clock;
static void show(const franka::GripperState& s){
  std::printf("{\"width\":%.6f,\"max_width\":%.6f,\"is_grasped\":%s}\n",s.width,s.max_width,s.is_grasped?"true":"false");
  std::fflush(stdout);
}
int main(int argc,char** argv){
  if(argc!=4)return 2;
  const double width=std::atof(argv[2]),speed=std::atof(argv[3]);
  if(!(width>=0&&width<=.08&&speed>0&&speed<=.05))return 2;
  // libfranka keeps its socket lock while it waits for the move to end, and only yields in between.
  // On one core that yield lets the stop thread in. On several cores a stop was measured to wait up to 0.86 s, on one core 0.01 s.
  cpu_set_t one;CPU_ZERO(&one);CPU_SET(sched_getcpu(),&one);sched_setaffinity(0,sizeof one,&one);
  bool ok=false,stopped=false;std::string error;
  try{
    franka::Gripper hand(argv[1]);
    show(hand.readOnce());
    std::atomic<bool> done{false};
    auto move=std::async(std::launch::async,[&]{
      struct End{std::atomic<bool>& d;~End(){d=true;}} end{done};return hand.move(width,speed);});
    auto watch=std::async(std::launch::async,[&]{while(!done)show(hand.readOnce());});
    const auto limit=Clock::now()+std::chrono::seconds(12);
    while(!done){
      pollfd in{0,POLLIN,0};
      if(!stopped&&(poll(&in,1,10)>0||Clock::now()>limit)){stopped=true;hand.stop();}
      else if(stopped)std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    try{ok=move.get();}catch(const franka::CommandException& e){if(!stopped)error=e.what();}
    watch.get();
    show(hand.readOnce());
  }catch(const std::exception& e){error=e.what();}
  for(char& c:error)if(c=='"'||c=='\\'||c<' ')c=' ';
  std::printf("{\"done\":true,\"ok\":%s,\"stopped\":%s,\"error\":\"%s\"}\n",ok?"true":"false",stopped?"true":"false",error.c_str());
  std::fflush(stdout);
  return error.empty()?0:1;
}
