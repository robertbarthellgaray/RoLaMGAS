/* Real 3D sphere meshes, physical ring radii and depth-tested paths.
 * Ring radii: NASA NSSDCA Uranus/Saturn ring fact sheets (km from center).
 * Uranus narrow rings use visible one-pixel centerlines at their true radii.
 */
(() => {
 'use strict';
 const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],unit=a=>{const n=Math.hypot(...a);return a.map(v=>v/n);};
 const rings={Uranus:[41837,42234,42571,44718,45661,47176,47627,48300,50024,51149].map(r=>({inner:r,outer:r,color:'#858d91',alpha:.65,line:true})),Saturn:[{inner:66900,outer:74510,color:'#817662',alpha:.12},{inner:74658,outer:91975,color:'#b5a58a',alpha:.35},{inner:91975,outer:117507,color:'#d8c7a5',alpha:.9},{inner:122340,outer:133410,color:'#c5b598',alpha:.75},{inner:133735,outer:136487,color:'#c5b598',alpha:.75},{inner:136522,outer:136780,color:'#c5b598',alpha:.75},{inner:139826,outer:139826,color:'#c9baa0',alpha:.7,line:true}]};
 const planetMaps={Mercury:'2k_mercury',Venus:'2k_venus_atmosphere',Earth:'2k_earth_daymap',Mars:'zula_mars.jpg',Moon:'2k_moon',Jupiter:'zula_jupiter.jpg',Saturn:'zula_saturn.png',Uranus:'zula_uranus.png',Neptune:'zula_neptune.jpg'};
 function sphereMesh(lat=40,lon=80){
  const positions=[],normals=[];
  function at(i,j){const p=i/lat*Math.PI,a=j/lon*2*Math.PI;return[Math.sin(p)*Math.cos(a),Math.sin(p)*Math.sin(a),Math.cos(p)];}
  for(let i=0;i<lat;i++)for(let j=0;j<lon;j++)for(const v of [at(i,j),at(i+1,j),at(i+1,j+1),at(i,j),at(i+1,j+1),at(i,j+1)]){positions.push(...v);normals.push(...v);}
  return {positions:new Float32Array(positions),normals:new Float32Array(normals)};
 }
 function ringMesh(inner,outer,pole,segments=256){
  const n=unit(pole),seed=Math.abs(n[0])<.9?[1,0,0]:[0,1,0],x=unit(seed.map((v,i)=>v-dot(seed,n)*n[i])),y=cross(n,x),positions=[],normals=[];
  const at=(r,i)=>x.map((v,k)=>r*(v*Math.cos(i*2*Math.PI/segments)+y[k]*Math.sin(i*2*Math.PI/segments)));
  for(let i=0;i<segments;i++)for(const v of inner===outer?[at(inner,i),at(inner,i+1)]:[at(inner,i),at(outer,i),at(outer,i+1),at(inner,i),at(outer,i+1),at(inner,i+1)]){positions.push(...v);normals.push(...n);}
  return {positions:new Float32Array(positions),normals:new Float32Array(normals)};
 }
 function create(changed=()=>{}){
  const canvas=document.createElement('canvas'),gl=canvas.getContext('webgl',{alpha:false,antialias:true,preserveDrawingBuffer:true});if(!gl)return null;
  function shader(type,source){const s=gl.createShader(type);gl.shaderSource(s,source);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s;}
  const vertex=`attribute vec3 aPosition;attribute vec3 aNormal;
   uniform mat3 uModel;uniform mat3 uNormal;uniform vec3 uCenter;uniform vec4 uProjection;uniform float uPerspective;uniform float uPointSize;
   varying vec3 vNormal;varying vec3 vPosition;varying vec3 vLocal;
   void main(){vec3 p=uCenter+uModel*aPosition;vPosition=p;vNormal=uNormal*aNormal;vLocal=aNormal;
    float eye=4.0-p.z;float w=mix(4.0,eye,uPerspective);
    float z=mix(((eye-.05)/31.95*2.0-1.0)*w,32.05/31.95*eye-3.2/31.95,uPerspective);
    gl_Position=vec4(p.x*4.0*uProjection.x+uProjection.z*w,p.y*4.0*uProjection.y+uProjection.w*w,z,w);gl_PointSize=uPointSize;}`;
  const fragment=`precision highp float;uniform vec4 uColor;uniform vec3 uLight;uniform float uKind;uniform float uPlanetRadius;uniform sampler2D uMap;uniform float uTextured;uniform float uFlipU;uniform vec3 uTexX;uniform vec3 uTexY;uniform vec3 uTexPole;
   varying vec3 vNormal;varying vec3 vPosition;varying vec3 vLocal;
   void main(){float shade=1.0;
    if(uKind<.5){shade=.055+.945*max(0.0,dot(normalize(vNormal),uLight));}
    else if(uKind>1.5){shade=.2+.8*abs(dot(normalize(vNormal),uLight));float b=dot(vPosition,uLight);float disc=b*b-dot(vPosition,vPosition)+uPlanetRadius*uPlanetRadius;
     if(b<0.0&&disc>0.0)shade=.10;}
    vec3 base=uColor.rgb;
    if(uTextured>.5){vec3 n=normalize(vLocal);vec2 uv=vec2(atan(dot(n,uTexY),dot(n,uTexX))/6.28318530718+.5,asin(clamp(dot(n,uTexPole),-1.0,1.0))/3.14159265359+.5);uv.x=mix(uv.x,1.0-uv.x,uFlipU);base=texture2D(uMap,uv).rgb;}
    gl_FragColor=vec4(base*shade,uColor.a);}`;
  const program=gl.createProgram();gl.attachShader(program,shader(gl.VERTEX_SHADER,vertex));gl.attachShader(program,shader(gl.FRAGMENT_SHADER,fragment));gl.linkProgram(program);if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));gl.useProgram(program);
  const loc={};for(const name of ['uModel','uNormal','uCenter','uProjection','uPerspective','uPointSize','uColor','uLight','uKind','uPlanetRadius','uMap','uTextured','uFlipU','uTexX','uTexY','uTexPole'])loc[name]=gl.getUniformLocation(program,name);
  // Load maps only when a body is resolved. Bound resident texture memory.
  const textures=new Map();gl.activeTexture(gl.TEXTURE0);gl.uniform1i(loc.uMap,0);
  function ensureTexture(body){
   if(textures.has(body)){const entry=textures.get(body);textures.delete(body);textures.set(body,entry);return entry;}
   const url=window.RoLaMGASBodyTextures?.[body]||(planetMaps[body]?'/gui_assets/planet_textures/'+planetMaps[body]+(planetMaps[body].includes('.')?'':'.jpg'):null);
   if(!url)return null;
   const entry={texture:gl.createTexture(),ready:false};textures.set(body,entry);
   if(textures.size>16){const [old,item]=textures.entries().next().value;gl.deleteTexture(item.texture);textures.delete(old);}
   gl.bindTexture(gl.TEXTURE_2D,entry.texture);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([255,255,255,255]));gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
   const image=new Image();image.onload=()=>{if(textures.get(body)!==entry||gl.isContextLost())return;gl.bindTexture(gl.TEXTURE_2D,entry.texture);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);entry.ready=true;changed();};image.onerror=()=>{entry.failed=true;changed();};image.src=url;return entry;
  }
  const pos=gl.getAttribLocation(program,'aPosition'),normal=gl.getAttribLocation(program,'aNormal'),dynamic=gl.createBuffer(),meshes=new Map();
  function upload(key,mesh){if(meshes.has(key))return meshes.get(key);const buffers=[gl.createBuffer(),gl.createBuffer()];for(const [i,data] of [mesh.positions,mesh.normals].entries()){gl.bindBuffer(gl.ARRAY_BUFFER,buffers[i]);gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);}const value={buffers,count:mesh.positions.length/3};meshes.set(key,value);return value;}
  const big=upload('sphere',sphereMesh()),small=upload('moon',sphereMesh(24,48));
  const color=(hex,a=1)=>[...([1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255)),a];
  const identity=[1,0,0,0,1,0,0,0,1];
  function setModel(model=identity,center=[0,0,0],normals=model){gl.uniformMatrix3fv(loc.uModel,false,model);gl.uniformMatrix3fv(loc.uNormal,false,normals);gl.uniform3fv(loc.uCenter,center);}
  function drawMesh(mesh,rgba,kind,mode=gl.TRIANGLES,textured=false){gl.uniform1f(loc.uTextured,textured?1:0);gl.uniform4fv(loc.uColor,rgba);gl.uniform1f(loc.uKind,kind);for(const [attribute,buffer] of [[pos,mesh.buffers[0]],[normal,mesh.buffers[1]]]){gl.bindBuffer(gl.ARRAY_BUFFER,buffer);gl.enableVertexAttribArray(attribute);gl.vertexAttribPointer(attribute,3,gl.FLOAT,false,0,0);}gl.drawArrays(mode,0,mesh.count);}
  function drawPoints(points,rgba,mode,size=1){gl.uniform1f(loc.uTextured,0);gl.bindBuffer(gl.ARRAY_BUFFER,dynamic);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(points.flat()),gl.STREAM_DRAW);gl.enableVertexAttribArray(pos);gl.vertexAttribPointer(pos,3,gl.FLOAT,false,0,0);gl.disableVertexAttribArray(normal);gl.vertexAttrib3f(normal,0,0,1);gl.uniform4fv(loc.uColor,rgba);gl.uniform1f(loc.uKind,1);gl.uniform1f(loc.uPointSize,size);gl.drawArrays(mode,0,points.length);}
  function render(s){
   if(gl.isContextLost())return false;
   const width=Math.round(s.width*s.ratio),height=Math.round(s.height*s.ratio);if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}gl.viewport(0,0,width,height);gl.clearColor(0,0,0,1);gl.clearDepth(1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);gl.depthMask(true);gl.disable(gl.CULL_FACE);gl.disable(gl.BLEND);gl.useProgram(program);
   const transform=v=>s.axes(v).map(x=>x/s.extent),rotation=[...s.axes([1,0,0]),...s.axes([0,1,0]),...s.axes([0,0,1])];
   gl.uniform4fv(loc.uProjection,[2*s.extent*s.scale/s.width,2*s.extent*s.scale/s.height,2*s.center[0]/s.width-1,1-2*s.center[1]/s.height]);gl.uniform1f(loc.uPerspective,s.is3d?1:0);gl.uniform3fv(loc.uLight,unit(s.axes(s.light||[0,0,1])));gl.uniform1f(loc.uPlanetRadius,s.planetRadius/s.extent);gl.uniform1f(loc.uPointSize,1);
   gl.activeTexture(gl.TEXTURE0);
   const texturePole=unit(s.pole||[0,0,1]),seed=Math.abs(texturePole[0])<.9?[1,0,0]:[0,1,0],textureX=unit(seed.map((v,i)=>v-dot(seed,texturePole)*texturePole[i])),textureY=cross(texturePole,textureX);
   gl.uniform3fv(loc.uTexX,textureX);gl.uniform3fv(loc.uTexY,textureY);gl.uniform3fv(loc.uTexPole,texturePole);
   for(const b of s.bodies){
    if(b.unresolved){setModel();drawPoints([transform(b.position)],color(b.color||'#e4edf3'),gl.POINTS,5*s.ratio);continue;}
    const orientation=window.RoLaMGASRotation?.basis(b.textureName||b.name,s.jd);
    gl.uniform1f(loc.uFlipU,(b.textureName||b.name)==='Jupiter'?1:0);
    gl.uniform3fv(loc.uTexX,orientation?.x||textureX);gl.uniform3fv(loc.uTexY,orientation?.y||textureY);gl.uniform3fv(loc.uTexPole,orientation?.pole||texturePole);
    const map=ensureTexture(b.textureName||b.name);if(map)gl.bindTexture(gl.TEXTURE_2D,map.texture);
    const size=b.physicalRadius/s.extent;setModel(rotation.map(v=>v*size),transform(b.position),rotation);drawMesh(b.parent?big:small,color(b.color||'#b5bfc5'),0,gl.TRIANGLES,!!map?.ready);
   }
   setModel();for(const line of s.lines){if(line.points.length>1)drawPoints(line.points.map(transform),color(line.color),gl.LINE_STRIP);}
   if(s.showRings!==false&&rings[s.parent]){
    gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false);setModel(rotation.map(v=>v/s.extent),[0,0,0],rotation);
    const pole=s.pole||[0,0,1];for(const ring of rings[s.parent]){const key=s.parent+ring.inner+ring.outer+pole.map(v=>v.toFixed(5)).join(',');const mesh=meshes.get(key)||upload(key,ringMesh(ring.inner,ring.outer,pole));drawMesh(mesh,color(ring.color,ring.alpha),2,ring.line?gl.LINES:gl.TRIANGLES);}
    gl.disable(gl.BLEND);gl.depthMask(true);
   }
   setModel();for(const e of s.events||[])drawPoints([transform(e.position)],color(e.color),gl.POINTS,5*s.ratio);
   if(s.craft)drawPoints([transform(s.craft)],[1,1,1,1],gl.POINTS,7*s.ratio);
   canvas.dataset.renderer='webgl-mesh';const map=textures.get(s.parent);canvas.dataset.planetTexture=map?.ready?s.parent:map?.failed?'unavailable':map?'loading':'untextured';return true;
  }
  return {canvas,render,gl};
 }
 window.SystemTourGeometry={create,sphereMesh,ringMesh,rings};
})();
