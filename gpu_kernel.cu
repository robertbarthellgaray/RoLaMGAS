// FP64 finite-thrust trajectories. One thread handles one complete trial.
// No fast-math: the independent CPU adaptive replay remains authoritative.
#define AU 149597870.7
#define DAY 86400.0
#define PI 3.14159265358979323846
__device__ double dot3(const double *a,const double *b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
__device__ double norm3(const double *a){return sqrt(dot3(a,a));}
__device__ void cross3(const double *a,const double *b,double *c){c[0]=a[1]*b[2]-a[2]*b[1];c[1]=a[2]*b[0]-a[0]*b[2];c[2]=a[0]*b[1]-a[1]*b[0];}
__device__ double capacity(double r,double t,const double *p){
 double degradation=p[10]==0?1.:pow(1-p[10],(p[11]+fmax(0.,t))/365.25);
 double solar=p[3]*degradation/(r*r);
 double age=p[11]+fmax(0.,t),up=fmin(1.,fmax(0.,age-p[14])),down=fmin(1.,fmax(0.,p[15]-age));
 double reactor=p[13]*up*up*(3-2*up)*down*down*(3-2*down);
 double available=fmax(0.,fmin(solar+reactor,p[5])-p[4]); if(available<p[6])return 0.;
 double fraction=1.; if(p[12]>0){double x=fmin(1.,fmax(0.,(available-p[6])/p[12]));fraction=x*x*(3-2*x);}
 return fraction*p[7]*fmin(p[0],2*p[2]*available/(9.80665*p[1]));
}
__device__ void rhs(double t,const double *y,const double *u,const double *p,double mu,double *f){
 double r=norm3(y),force=capacity(r,t,p),un=norm3(u),mass=fmax(y[6]*p[8],p[9]);
 for(int i=0;i<3;i++){f[i]=y[i+3];f[i+3]=-mu*y[i]/(r*r*r)+force*u[i]/mass*DAY*DAY/(1000*AU);}
 f[6]=-force*un/(9.80665*p[1])*DAY/p[8]; f[7]=force*un/mass*DAY/1000;
}
__device__ bool stumpff(double z,double &c,double &s){
 if(z>1e-7){double a=sqrt(z);c=(1-cos(a))/z;s=(a-sin(a))/(a*a*a);}
 else if(z< -1e-7){double a=sqrt(-z);if(a>600)return false;c=(cosh(a)-1)/(-z);s=(sinh(a)-a)/(a*a*a);}
 else{c=.5-z/24+z*z/720;s=1./6-z/120+z*z/5040;}return true;
}
__device__ bool coast(const double *y,double days,double mu,double *out,double &rmin){
 double pmu=mu*AU*AU*AU/(DAY*DAY),r0[3],v0[3],r1[3],v1[3];
 for(int i=0;i<3;i++){r0[i]=y[i]*AU;v0[i]=y[i+3]*AU/DAY;}
 double radius=norm3(r0),root=sqrt(pmu),rv=dot3(r0,v0)/root,alpha=2/radius-dot3(v0,v0)/pmu,dt=days*DAY;
 double lo=0,hi=fmax(root*dt/radius,1.),c=0,s=0;
 if(alpha< -1e-14){double length=1/sqrt(-alpha);hi=fmax(length*asinh(root*dt/(radius*length)),1.);}
 int n=0;
 for(;n<80;n++){if(!stumpff(alpha*hi*hi,c,s))return false;double value=rv*hi*hi*c+(1-alpha*radius)*hi*hi*hi*s+radius*hi-root*dt;if(value>=0)break;hi*=2;}
 if(n==80)return false;double x=(lo+hi)/2;
 for(n=0;n<120;n++){
  double z=alpha*x*x;if(!stumpff(z,c,s))return false;
  double value=rv*x*x*c+(1-alpha*radius)*x*x*x*s+radius*x-root*dt;
  if(fabs(value)<fmax(root*1e-6,fabs(root*dt)*4e-14))break;
  if(value>0)hi=x;else lo=x;
  double derivative=rv*x*(1-z*s)+(1-alpha*radius)*x*x*c+radius,trial=x-value/derivative;
  x=(lo<trial && trial<hi)?trial:(lo+hi)/2;
 }
 if(n==120)return false;
 double f=1-x*x*c/radius,g=dt-x*x*x*s/root;
 for(int i=0;i<3;i++)r1[i]=f*r0[i]+g*v0[i];double rr=norm3(r1);
 double fdot=root/(rr*radius)*(alpha*x*x*x*s-x),gdot=1-x*x*c/rr;
 for(int i=0;i<3;i++)v1[i]=fdot*r0[i]+gdot*v0[i];
 for(int i=0;i<8;i++)out[i]=y[i];for(int i=0;i<3;i++){out[i]=r1[i]/AU;out[i+3]=v1[i]*DAY/AU;}
 double h[3],e[3];cross3(r0,v0,h);cross3(v0,h,e);for(int i=0;i<3;i++)e[i]=e[i]/pmu-r0[i]/radius;
 double ecc=norm3(e),energy=dot3(v0,v0)/2-pmu/radius;bool crosses=false;rmin=fmin(radius,rr);
 if(energy<0 && ecc>1e-10){double a=-pmu/(2*energy),motion=sqrt(pmu/(a*a*a));
  double anomaly=atan2(dot3(r0,v0)/(ecc*sqrt(pmu*a)),(1-radius/a)/ecc);
  double mean=fmod(anomaly-ecc*sin(anomaly),2*PI);if(mean<0)mean+=2*PI;
  double until=fmod(2*PI-mean,2*PI)/motion;crosses=dt>=until-1e-6;
 }else if(energy>=0)crosses=dot3(r0,v0)<=0 && dot3(r1,v1)>=0;
 if(crosses)rmin=fmin(rmin,dot3(h,h)/(pmu*(1+ecc)));rmin/=AU;return true;
}
extern "C" __global__ void propagate_trials(const double *starts,const double *edges,const double *controls,
 const int *counts,const double *ages,const double *vehicle,int trials,int legs,int width,double step,double mu,
 double *ends,double *minima,int *status){
 int trial=blockIdx.x*blockDim.x+threadIdx.x;if(trial>=trials)return;
 double mass=vehicle[8];status[trial]=0;
 for(int leg=0;leg<legs;leg++){
  int q=trial*legs+leg;double p[16],y[8];for(int i=0;i<16;i++)p[i]=vehicle[i];p[8]=fmax(mass,p[9]);p[11]=ages[q];
  for(int i=0;i<3;i++){y[i]=starts[q*6+i]/AU;y[i+3]=starts[q*6+i+3]*DAY/AU;}y[6]=1;y[7]=0;
  double minimum=norm3(y);
  for(int j=0;j<counts[q];j++){
   double a=edges[q*(width+1)+j],b=edges[q*(width+1)+j+1],duration=b-a;
   const double *u=controls+(q*width+j)*3;bool no_command=dot3(u,u)<1e-28;
   bool future_reactor=p[13]>0 && p[11]+a<p[14]+1 && p[11]+b>p[14];
   bool no_power=!future_reactor && capacity(norm3(y),a,p)==0 && dot3(y,y+3)>0;
   if(no_command || no_power){double out[8],rmin;
    if(!coast(y,duration,mu,out,rmin)){status[trial]=1;return;}
    double energy=dot3(y+3,y+3)/2-mu/norm3(y),period=1e300;
    if(energy<0){double sem=-mu/(2*energy);period=2*PI*sqrt(sem*sem*sem/mu);}
    if(no_command || (dot3(out,out+3)>0 && duration<period/2)){
     for(int i=0;i<8;i++)y[i]=out[i];minimum=fmin(minimum,rmin);continue;
    }
   }
   int n=max(1,(int)ceil(duration/step));double h=duration/n;
   for(int k=0;k<n;k++){
    double t=a+k*h,ka[8],kb[8],kc[8],kd[8],temp[8];rhs(t,y,u,p,mu,ka);
    for(int i=0;i<8;i++)temp[i]=y[i]+h*ka[i]/2;rhs(t+h/2,temp,u,p,mu,kb);
    for(int i=0;i<8;i++)temp[i]=y[i]+h*kb[i]/2;rhs(t+h/2,temp,u,p,mu,kc);
    for(int i=0;i<8;i++)temp[i]=y[i]+h*kc[i];rhs(t+h,temp,u,p,mu,kd);
    for(int i=0;i<8;i++)y[i]+=h*(ka[i]+2*kb[i]+2*kc[i]+kd[i])/6;
    minimum=fmin(minimum,norm3(y));
   }
  }
  for(int i=0;i<8;i++){if(!isfinite(y[i])){status[trial]=2;return;}ends[q*8+i]=y[i];}
  minima[q]=minimum;mass=y[6]*p[8];
 }
}
