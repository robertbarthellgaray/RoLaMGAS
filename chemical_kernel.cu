// FP64 chemical Lambert discovery, GPLv3.
// Izzo equations adapted from lamberthub/universal_solvers/izzo.py
// (Jorge Martinez Garrido and lamberthub contributors, GPLv3).
// Final acceptance and refinement are independently replayed by dynamics.Model.
// Included after gpu_kernel.cu so vector and universal-Kepler helpers are shared.
__device__ double chem_y(double x,double l){return sqrt(1-l*l*(1-x*x));}
__device__ double chem_t(double x,double y,double l,int m){
 if(m==0 && x>sqrt(.6) && x<sqrt(1.4)){
  double eta=y-l*x,z=(1-l-x*eta)/2,res=1,term=1;
  if(z>=1)return nan("");
  for(int i=0;i<10000;i++){term*= (3.+i)/(2.5+i)*z;double old=res;res+=term;if(res==old)break;}
  return (eta*eta*eta*(4./3)*res+4*l*eta)/2;
 }
 double psi=x<1?acos(fmax(-1.,fmin(1.,x*y+l*(1-x*x)))):asinh((y-x*l)*sqrt(x*x-1));
 return ((psi+m*PI)/sqrt(fabs(1-x*x))-x+l*y)/(1-x*x);
}
__device__ void chem_derivatives(double x,double y,double t,double l,double &d,double &dd,double &ddd){
 double l3=l*l*l,z=1-x*x;
 d=(3*t*x-2+2*l3*x/y)/z;
 dd=(3*t+5*x*d+2*(1-l*l)*l3/(y*y*y))/z;
 ddd=(7*x*dd+8*d-6*(1-l*l)*l3*l*l*x/pow(y,5))/z;
}
__device__ bool chem_lambert(const double *a,const double *b,double days,int m,bool low,bool pro,double mu,double *va,double *vb){
 if(!(days>1e-6) || m<0)return false;
 double chord[3],ra=norm3(a),rb=norm3(b),h[3],ir[3],jr[3],ta[3],tb[3];
 for(int j=0;j<3;j++){chord[j]=b[j]-a[j];ir[j]=a[j]/ra;jr[j]=b[j]/rb;}
 double c=norm3(chord),s=(ra+rb+c)/2;cross3(ir,jr,h);double hn=norm3(h);
 if(!(ra>0 && rb>0 && hn>1e-14 && c>0))return false;
 for(int j=0;j<3;j++)h[j]/=hn;
 double l=sqrt(1-fmin(1.,c/s));
 if(h[2]<0){l=-l;cross3(ir,h,ta);cross3(jr,h,tb);}else{cross3(h,ir,ta);cross3(h,jr,tb);}
 if(!pro){l=-l;for(int j=0;j<3;j++){ta[j]=-ta[j];tb[j]=-tb[j];}}
 double T=sqrt(2*mu/(s*s*s))*days*DAY,t0=acos(l)+l*sqrt(1-l*l);
 int maxm=(int)floor(T/PI);
 if(maxm>0 && T<t0+maxm*PI){
  double x=.1,ti=chem_t(x,chem_y(x,l),l,maxm);bool converged=false;
  for(int i=0;i<60;i++){
   double y=chem_y(x,l),d,dd,ddd;chem_derivatives(x,y,ti,l,d,dd,ddd);
   double next=x-2*d*dd/(2*dd*dd-d*ddd);
   if(!isfinite(next))return false;
   if(fabs(next-x)<1e-10+1e-11*fabs(x)){x=next;converged=true;break;}x=next;
  }
  if(!converged)return false;
  if(T<chem_t(x,chem_y(x,l),l,maxm))maxm--;
 }
 if(m>maxm)return false;
 double x;
 if(m==0){double t1=2*(1-l*l*l)/3;
  if(T>=t0)x=pow(t0/T,2./3)-1;
  else if(T<t1)x=2.5*t1/T*(t1-T)/(1-pow(l,5))+1;
  else x=exp(log(2.)*log(T/t0)/log(t1/t0))-1;
 }else{
  double al=pow((m*PI+PI)/(8*T),2./3),ar=pow(8*T/(m*PI),2./3);
  double xl=(al-1)/(al+1),xr=(ar-1)/(ar+1);x=low?fmax(xl,xr):fmin(xl,xr);
 }
 bool converged=false;
 for(int i=0;i<60;i++){
  double y=chem_y(x,l),t=chem_t(x,y,l,m),f=t-T,d,dd,ddd;chem_derivatives(x,y,t,l,d,dd,ddd);
  double next=x-f*(d*d-f*dd/2)/(d*(d*d-f*dd)+ddd*f*f/6);
  if(!isfinite(next))return false;
  if(fabs(next-x)<1e-10+1e-11*fabs(x)){x=next;converged=true;break;}x=next;
 }
 if(!converged)return false;
 double y=chem_y(x,l),gamma=sqrt(mu*s/2),rho=(ra-rb)/c,sigma=sqrt(fmax(0.,1-rho*rho));
 double vr1=gamma*((l*y-x)-rho*(l*y+x))/ra,vr2=-gamma*((l*y-x)+rho*(l*y+x))/rb;
 double vt=gamma*sigma*(y+l*x);
 for(int j=0;j<3;j++){va[j]=vr1*ir[j]+vt/ra*ta[j];vb[j]=vr2*jr[j]+vt/rb*tb[j];if(!isfinite(va[j])||!isfinite(vb[j]))return false;}
 return true;
}
extern "C" __global__ void chemical_trials(const double *states,const double *dates,const int *branches,
 const double *controls,int trials,int n,double mu,double cmin,double cmax,
 double *velocities,double *burns,double *energy,int *status){
 int q=blockIdx.x*blockDim.x+threadIdx.x;if(q>=trials)return;
 status[q]=1;energy[q]=nan("");
 for(int leg=0;leg<n-1;leg++){
  const double *a=states+(q*n+leg)*6,*b=a+6,*u=controls+(q*(n-1)+leg)*4;
  const int *branch=branches+leg*3;
  double days=dates[q*n+leg+1]-dates[q*n+leg],va[3],vb[3];
  if(!chem_lambert(a,b,days,branch[0],branch[1],branch[2],mu,va,vb))return;
  for(int j=0;j<3;j++)va[j]+=u[j+1];
  if(leg==0){double v[3];for(int j=0;j<3;j++)v[j]=va[j]-a[j+3];energy[q]=dot3(v,v);
   if(!isfinite(energy[q]))return;
   if(energy[q]<cmin-1e-8 || energy[q]>cmax+1e-8){status[q]=2;return;}
  }
  int out=q*(n-1)+leg;burns[out]=0;
  if(u[0]>0){
   double start[8]={0},end[8],rmin,rd[3],after[3],v[3];
   for(int j=0;j<3;j++){start[j]=a[j]/AU;start[j+3]=va[j]*DAY/AU;}
   if(!coast(start,days*u[0],mu*DAY*DAY/(AU*AU*AU),end,rmin))return;
   for(int j=0;j<3;j++)rd[j]=end[j]*AU;
   if(!chem_lambert(rd,b,days*(1-u[0]),0,true,branch[2],mu,after,vb))return;
   for(int j=0;j<3;j++)v[j]=after[j]-end[j+3]*AU/DAY;
   burns[out]=norm3(v);
  }
  for(int j=0;j<3;j++){velocities[out*6+j]=va[j];velocities[out*6+j+3]=vb[j];}
 }
 status[q]=0;
}
