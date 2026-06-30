---
title: "GOTUATO_Technical Documentation"
type: literature_note
tags: [research, pdf_import]
---

# GOTUATO_Technical Documentation

 
 
                                                                                                 Technical Documentation and System Design                                                         
January 2026                                                                            ≤23V, Low-Powered GPS System for AI Mapping, Real-time Vehicle Tracking, 
 
 
 
Figure 1: System Block Diagram                                                              Figure 2: On-going development board 
                              
 
 
 
 
 
 
   
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
SIM800L                             Product Folder 
 
PCF8574                             Technical Documentation 
NEO-6M                              Product Folder 
high temperature environment  
ESP32 VROOM 32D          Datasheet 
•    Low-power  system  application  deployed  in  harsh  and 
MP2307                              Datasheet 
and cloud systems 
 
•    Real-time vehicle tracking powered by cellu lar networks 
Resources 
 
controlling system idle and active states.                             Application 
power consumption rate and current by actively 
•    Operating temperature: −40°C to 85°C 
gathering using sleep-to-active cycling, minimizing 
visualization solutions 
routing protocols. The system shows GPS/GSM data 
and tools for web-based data management and 
optimizing through fi rmware design and  enhanced 
•    Compatibility with AWS IoT  Core Cloud infrastructure 
GPS/GSM with reduced interference losses by 
using ESP Deep Sleep power saving mode  
achieved 4G LTE cellular data communications and 
•    Low-power consumption by idle and active cycling 
for fast data retrieval and communications. The system 
memory 
a clock speed up to 240MHz, leveraging high speeds 
4G LTE cellular communication and Micro SD Card 
system is built around the ESP32  microcontroller with 
•    Designed to support online and offline data logging  with 
systems/packs operating with a voltage up  to 23V. The 
modem with MQTT protocol in small PCB form factor 
This system can be powered with Li-on battery 
•    Real-time location reporting using onboard GSM 
storage capabilities, and cloud-based configuration. 
peak of 4-A 
solution featuring real-time location reporting, offline 
퐴푅푀푆
systems/packs) delivering continuous 3-A   with a 
comprehensive GPS and GSM based vehicle tracking 
•    Operates at 5-V to ≤23-V DC (using Li-on battery 
This technical documentation demonstrates a 
 
Description                                                                          Features 
 
Prepared by: Liam Erros C. Gotuato 
 
Design 
Vehicle Tracking, Technical Documentation and System 
≤23-V, Low-Powered GPS System for AI Mapping, Real-time 
Technical Documentation 
 
1 
 
----------------Page (0) Break----------------
 
Technical Documentation and System Design
 
≤23V, Low-Powered GPS System for AI Mapping, Real-time Vehicle Tracking,                                                                                January 2026
 
                                   
 
 
 
                                                                                                Figure 3: Electronic Schematic 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
thermal performance under maximum load conditions.  
performance,  cellular  connectivity  reliability,  data  logging  capacity,  cloud  synchronization  latency,  and 
conditions.  The  test  report  evaluates  power  consumption  in  active  and  sleep  states,  GPS  acquisition 
The system supports operating temperatures from  -40°C to 85°C for deployment in extreme environmental 
band support (850/900/1800/1900 MHz) for global depl oyment. 
sensitivity of -161 dBm. The SIM800L GSM/GPRS module enables 4G LTE cellular connectivity with quad -
The NEO-6M GPS module provides reliable positioning with cold start times under 27 seconds and tracking 
ESP32 and peripheral modules, supporting continuous operation up to 3A with peak capability of 4A  
down converter is used to efficiently regulate 5V-23V Li-ion battery voltage down to the 3.3V required by the 
Fi/Bluetooth, and extensive peripheral interfaces in a compact surface  -mount package. The MP2307 step -
This system uses the ESP32-WROOM-32D module featuring dual-core 240 MHz processing, integrated Wi-
uptime. 
management  is  a  priority  to  enable  prolonged operation  without  much intervention  ensuring  top  system 
systems require  sophisticated   hardware  to  be executed, and with limited power in    deployed units , power 
capabilities,  low  power  consumption  modes,  and  extensive  development  ecosystem.  Vehicle  tracking 
become increasingly popular for IoT tracking applications due to its high processing speed, built-in wireless 
tower  triangulation  for  enhanced  accuracy  and  redundancy.  The  ESP32  microcontroller  platform  has 
Modern tracking devices integrate multiple positioning technologies including GPS, GLONASS, and cellular 
Vehicle tracking systems are available in different power configurations and communication protocols.  
platforms enables centralized data management, advanced analytics, and remote configuration capabilities. 
transmission, and lower latency compared to older 2G/3G technologies. The integration of cloud computing 
Most  advanced  tracking  systems  use  4G  LTE  cellular  networks,  offering  superior  coverage,  faster  data 
rechargeable lithium-ion battery packs. 
typically  connect  to  vehicle  electrical  systems  (12V/24V  automotive  batteries),  while  portable  units  use 
can be either hardwired to vehicle power or battery  -powered for portable applications. Hardwired systems 
communication networks to provide real -time location data and vehicle status monitoring.   These systems 
construction.   Modern   tracking   solutions   leverage   GPS   satellite   technology   combined   with   cellular 
security applications across various industries including transportation, delivery services, agriculture, and 
Vehicle tracking systems are essential for fleet management, asset monitoring, logistics optimization, and 
 
System Description 
 
 
 
 
System Description                                                                                                                                                          
 
----------------Page (1) Break----------------
 
 
            Tracking, Technical Documentation and System Design 
January 2026                                                                                               ≤23V, Low-Powered GPS System for AI Mapping, Real-time Vehicle  
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
 
Date Prepared: 29/01/2026 
 
Signature over printed name 
Proponent/ Project Implementer                                                           
Liam Erros Gotuato                       .                      
 
 
 
 
       System Description 
 
----------------Page (2) Break----------------
