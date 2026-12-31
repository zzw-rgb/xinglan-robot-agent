// Sensor telemetry only. No control, gripper command, recovery or configuration API.
#include <franka/robot.h>
#include <franka/gripper.h>
#include <chrono>
#include <iostream>
#include <iomanip>
#include <atomic>
#include <thread>
#include <mutex>
#include <algorithm>
using Clock=std::chrono::steady_clock;
static const char* address="172.16.0.2";
struct Snapshot {
  double width=0,maximum=0;
  bool grasped=false;
  uint64_t stamp=0;
  Clock::time_point received{};
};
std::mutex guard;
Snapshot hand;
std::atomic<bool> done{false};
void receive_hand(){
  try{
    franka::Gripper g(address);
    while(!done){
      const auto s=g.readOnce();
      auto now=Clock::now();
      {
        std::lock_guard<std::mutex> lock(guard);
        if(s.time.toMSec()>hand.stamp)
          hand={s.width*1000,s.max_width*1000,s.is_grasped,s.time.toMSec(),now};
      }
      std::this_thread::sleep_for(std::chrono::milliseconds(35));
    }
  }catch(const std::exception&){std::lock_guard<std::mutex> lock(guard);hand={};}
}
template<class A> bool any(const A& a){return std::any_of(a.begin(),a.end(),[](double x){return x!=0;});}
template<class A> void field(const A& a){
  char sep='[';for(double x:a){std::cout<<sep<<x;sep=',';}std::cout<<']';
}
int main(){
  std::thread reader;
  int code=0;
  try{
    franka::Robot robot(address,franka::RealtimeConfig::kIgnore);
    reader=std::thread(receive_hand);
    auto next=Clock::now();
    const auto end=next+std::chrono::seconds(300);
    bool touch=false,impact=false;
    robot.read([&](const franka::RobotState& s){
      auto now=Clock::now();
      touch|=any(s.joint_contact)||any(s.cartesian_contact);
      impact|=any(s.joint_collision)||any(s.cartesian_collision);
      if(now>=next){
        Snapshot h;
        {std::lock_guard<std::mutex> lock(guard);h=hand;}
        auto age=std::chrono::duration_cast<std::chrono::milliseconds>(now-h.received).count();
        std::cout<<std::setprecision(12)<<"{\"q\":";field(s.q);
        std::cout<<",\"dq\":";field(s.dq);
        std::cout<<",\"O_T_EE\":";field(s.O_T_EE);
        std::cout<<",\"force_base\":";field(s.O_F_ext_hat_K);
        std::cout<<",\"mode\":"<<s.robot_mode<<",\"error\":"<<(bool)s.current_errors
                 <<",\"errors\":"<<std::string(s.current_errors)<<",\"last_errors\":"<<std::string(s.last_motion_errors)
                 <<",\"t_ms\":"<<s.time.toMSec()<<std::boolalpha
                 <<",\"contact\":"<<touch<<",\"collision\":"<<impact<<",\"hand\":";
        if(h.stamp && age>=0 && age<=160){
          std::cout<<"{\"width_mm\":"<<h.width<<",\"max_mm\":"<<h.maximum
                   <<",\"grasped\":"<<h.grasped<<",\"t_ms\":"<<h.stamp<<",\"age_ms\":"<<age<<"}";
        }else std::cout<<"null";
        std::cout<<std::noboolalpha<<"}"<<std::endl;
        touch=impact=false;next=now+std::chrono::milliseconds(100);
      }
      return now<end && std::cout.good();
    });
  }catch(const std::exception& e){std::cerr<<e.what()<<std::endl;code=1;}
  done=true;
  if(reader.joinable())reader.join();
  return code;
}
